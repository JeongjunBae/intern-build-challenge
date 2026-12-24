"""FastAPI routes and static delivery of the TypeScript workbench."""

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .models import Database, ImportBatch, Observation, Property
from .rules import FIELDS, SOURCE_WEIGHTS
from .service import (
    MAX_CSV_BYTES, ImportError, ReviewError, StaleReviewError, apply_review_tag_policy, dashboard, export_csv,
    import_csv, list_properties, observation_summary, property_detail, review_property,
)

ROOT = Path(__file__).resolve().parents[2]


class ReviewRequest(BaseModel):
    action: Literal["approve", "reject", "edit"]
    version: int = Field(ge=0)
    edits: dict[str, str | int | float | None] = Field(default_factory=dict)
    source_selections: dict[str, int] = Field(default_factory=dict)
    note: str = Field(default="", max_length=1000)


def create_app(database=None):
    database = database or Database()

    @asynccontextmanager
    async def lifespan(app):
        database.initialize()
        with database.Session() as session:
            apply_review_tag_policy(session)
        baseline_path = ROOT / "data" / "properties.csv"
        with database.Session() as session:
            import_csv(session, baseline_path.name, baseline_path.read_bytes(), baseline=True)
        yield
        database.engine.dispose()

    app = FastAPI(title="Property Ledger", version="1.0.0", lifespan=lifespan)

    def get_session():
        with database.Session() as session:
            yield session

    @app.get("/api/health")
    def health(session: Session = Depends(get_session)):
        session.execute(text("SELECT 1"))
        return {"status": "ok"}

    @app.get("/api/dashboard")
    def get_dashboard(session: Session = Depends(get_session)):
        return dashboard(session)

    @app.get("/api/properties")
    def get_properties(session: Session = Depends(get_session)):
        return list_properties(session)

    @app.get("/api/properties/{property_id}")
    def get_property(property_id: int, session: Session = Depends(get_session)):
        property = session.get(Property, property_id)
        if property is None:
            raise HTTPException(404, "Property not found.")
        return property_detail(session, property)

    @app.post("/api/properties/{property_id}/review")
    def review(property_id: int, request: ReviewRequest, session: Session = Depends(get_session)):
        try:
            property = review_property(session, property_id, action=request.action, version=request.version, edits=request.edits, note=request.note.strip(), source_selections=request.source_selections)
        except StaleReviewError as exc:
            raise HTTPException(409, str(exc)) from exc
        except ReviewError as exc:
            raise HTTPException(422, str(exc)) from exc
        if property is None:
            raise HTTPException(404, "Property not found.")
        return property_detail(session, property)

    def run_import(session, filename, data):
        try:
            return import_csv(session, filename, data)
        except ImportError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/imports")
    def upload(file: UploadFile = File(...), session: Session = Depends(get_session)):
        if not (file.filename or "").lower().endswith(".csv"):
            raise HTTPException(422, "Choose a .csv file.")
        return run_import(session, file.filename, file.file.read(MAX_CSV_BYTES + 1))

    @app.post("/api/imports/sample")
    def upload_sample(session: Session = Depends(get_session)):
        path = ROOT / "data" / "messy-properties.csv"
        return run_import(session, path.name, path.read_bytes())

    @app.get("/api/imports/{batch_id}/quarantine")
    def quarantine(batch_id: int, session: Session = Depends(get_session)):
        if session.get(ImportBatch, batch_id) is None:
            raise HTTPException(404, "Import not found.")
        rows = session.scalars(select(Observation).where(Observation.batch_id == batch_id, Observation.property_id.is_(None)))
        return [observation_summary(row) for row in rows]

    @app.get("/api/export.csv")
    def export(reviewed_only: bool = False, session: Session = Depends(get_session)):
        return Response(export_csv(session, reviewed_only), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=property-ledger.csv"})

    @app.get("/api/rules")
    def rules():
        return {"source_weights": SOURCE_WEIGHTS, "fields": {field: {"label": rule.label, "kind": rule.kind, "method": rule.method, "group": rule.group, "minimum": rule.minimum, "maximum": rule.maximum, "suspicious_minimum": rule.suspicious_minimum, "suspicious_maximum": rule.suspicious_maximum} for field, rule in FIELDS.items()}}

    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(dist / "index.html")

    return app


app = create_app()
