import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.models import Database, ImportBatch, Observation, Property
from app.service import import_csv

ROOT = Path(__file__).resolve().parents[2]


def upload(client, content, name="input.csv"):
    return client.post("/api/imports", files={"file": (name, content, "text/csv")})


def test_seed_import_review_and_persistence(tmp_path):
    url = f"sqlite:///{tmp_path / 'test.sqlite3'}"
    with TestClient(create_app(Database(url))) as client:
        initial = client.get("/api/dashboard").json()
        assert initial["properties"] == initial["observations"] == initial["ready"] == 30
        assert initial["needs_review"] == 0
        assert initial["imports"][0]["baseline"] is True
        response = client.post("/api/imports/sample")
        assert response.status_code == 200
        report = response.json()
        assert report["records_received"] == 187
        assert report["new_properties"] == 90
        assert report["updated_properties"] == 30
        assert report["merged_observations"] == 97
        assert report["before"]["duplicate"] == 97
        assert report["after"].get("duplicate", 0) == 0
        all_properties = client.get("/api/properties").json()
        matched = next(item for item in all_properties if item["values"]["address"] == "1238 Ash Dr")
        refs = matched["record_refs"]
        assert len(refs) == matched["observation_count"]
        assert any(ref["record_id"] == "R0070" and ref["address"] == "1238 Ash Drive" and ref["source"] == "Legacy system" for ref in refs)
        matched_detail = client.get(f"/api/properties/{matched['id']}").json()
        assert matched_detail["record_refs"] == refs
        assert {ref["observation_id"] for ref in refs} == {observation["id"] for observation in matched_detail["observations"]}
        property = next(item for item in all_properties if item["values"]["address"] == "9678 Magnolia Ct")
        assert property["values"]["list_price"] == 144000
        assert property["observation_count"] == 5
        assert property["values"]["zip"] == "30361"
        assert any(tag["field"] == "zip" and tag["code"] == "inferred" for tag in property["tags"])
        assert property["review_status"] == "needs_review"
        detail = client.get(f"/api/properties/{property['id']}").json()
        assert any(candidate["raw_value"] == "1200" for candidate in detail["evidence"]["list_price"]["candidates"])
        assert client.post("/api/imports/sample").json()["repeat_upload"] is True
        assert client.get("/api/dashboard").json()["observations"] == 217
        response = client.post(f"/api/properties/{property['id']}/review", json={"action": "edit", "version": property["version"], "edits": {"list_price": "145000"}, "note": "Verified current value"})
        assert response.status_code == 200
        assert response.json()["values"]["list_price"] == 145000
        assert response.json()["review_status"] == "approved"

    with TestClient(create_app(Database(url))) as client:
        detail = client.get(f"/api/properties/{property['id']}").json()
        assert detail["values"]["list_price"] == 145000
        assert detail["review_status"] == "approved"
        assert any(event["action"] == "edited" for event in detail["audit"])
        later = b"record_id,id,address,city,state,source,list_price\nnew,P999,9678 Magnolia Court,Atlanta,GA,Partner Feed,150000\n"
        report = upload(client, later).json()
        assert report["updated_properties"] == 1
        assert report["new_properties"] == 0
        current = client.get(f"/api/properties/{property['id']}").json()
        assert current["observation_count"] == 6
        assert current["values"]["list_price"] == 145000
        assert current["review_status"] == "needs_review"
        stale = client.post(f"/api/properties/{property['id']}/review", json={"action": "approve", "version": detail["version"]})
        assert stale.status_code == 409
        rejected = client.post(f"/api/properties/{property['id']}/review", json={"action": "reject", "version": current["version"], "note": "Needs external confirmation"})
        assert rejected.status_code == 200
        rows = list(csv.DictReader(io.StringIO(client.get("/api/export.csv").text)))
        assert len(rows) == 119
        assert not any(row["property_id"] == str(property["id"]) for row in rows)
        assert all("review_tags" in row for row in rows)


def test_bad_identity_quarantine_and_unseen_record_ids(tmp_path):
    with TestClient(create_app(Database(f"sqlite:///{tmp_path / 'test.sqlite3'}"))) as client:
        assert upload(client, b"invalid,headers\n1,2\n").status_code == 422
        assert client.get("/api/dashboard").json()["observations"] == 30
        content = b"id,address,city,state,source,beds\nP1,12 Main St,Dallas,TX,Legacy,3\nP1,12 Main St,Houston,TX,Legacy,4\nP2,,Dallas,TX,Legacy,5\n"
        result = upload(client, content).json()
        assert result["new_properties"] == 2
        assert result["quarantined"] == 1
        assert len(client.get(f"/api/imports/{result['id']}/quarantine").json()) == 1
        assert client.get("/api/dashboard").json()["properties"] == 32
        # Different file bytes, one identical source row, one new observation.
        extra = b"id,address,city,state,source,beds\nP1,12 Main St,Dallas,TX,Legacy,3\nP9,12 Main Street,Dallas,TX,Partner Feed,4\n"
        merged = upload(client, extra).json()
        assert merged["already_seen"] == 1
        assert merged["new_properties"] == 0
        assert merged["updated_properties"] == 1
        assert client.get("/api/dashboard").json()["observations"] == 34
        properties = client.get("/api/properties").json()
        dallas = next(item for item in properties if item["values"]["city"] == "Dallas" and item["values"]["address"] == "12 Main St")
        assert dallas["values"]["beds"] == 4
        assert dallas["review_status"] == "needs_review"
        assert client.post(f"/api/properties/{dallas['id']}/review", json={"action": "edit", "version": dallas["version"], "edits": {"beds": "abc"}}).status_code == 422
        assert client.post(f"/api/properties/{dallas['id']}/review", json={"action": "approve", "version": dallas["version"]}).status_code == 200
        ready = list(csv.DictReader(io.StringIO(client.get("/api/export.csv?reviewed_only=true").text)))
        assert len(ready) == 31


def test_initial_catalog_backfills_existing_import_without_superseding_its_source(tmp_path):
    url = f"sqlite:///{tmp_path / 'legacy.sqlite3'}"
    database = Database(url)
    database.initialize()
    source = b"address,city,state,source,list_price\n1525 Hickory Ln,Fort Worth,TX,Partner Feed,160000\n"
    with database.Session() as session:
        import_csv(session, "previous-import.csv", source)
    database.engine.dispose()

    with TestClient(create_app(Database(url))) as client:
        catalog = client.get("/api/dashboard").json()
        assert catalog["properties"] == 30
        assert catalog["observations"] == 31
        assert len(catalog["imports"]) == 2
        property = next(item for item in client.get("/api/properties").json() if item["values"]["address"] == "1525 Hickory Ln")
        assert property["values"]["list_price"] == 160000
        assert property["observation_count"] == 2
        assert any(tag["code"] == "conflict" and tag["field"] == "list_price" for tag in property["tags"])

    with TestClient(create_app(Database(url))) as client:
        assert client.get("/api/dashboard").json()["observations"] == 31


def test_listing_date_policy_removes_existing_review_flags_and_preserves_evidence(tmp_path):
    url = f"sqlite:///{tmp_path / 'dates.sqlite3'}"
    dates = b"address,city,state,source,listed_date\n1525 Hickory Ln,Fort Worth,TX,Partner Feed,02-04-2026\n1525 Hickory Ln,Fort Worth,TX,County Records,2026-06-01\n"
    with TestClient(create_app(Database(url))) as client:
        report = upload(client, dates).json()
        assert report["properties_needing_review"] == 0
        assert "ambiguous_date" not in report["before"]
        assert report["after"] == {}
        property = next(item for item in client.get("/api/properties").json() if item["values"]["address"] == "1525 Hickory Ln")
        assert property["review_status"] == "ready"
        assert not any(tag["field"] == "listed_date" for tag in property["tags"])
        property_id = property["id"]
        version = property["version"]

    database = Database(url)
    with database.Session() as session:
        property = session.get(Property, property_id)
        property.tags = [*property.tags, {"field": "listed_date", "code": "conflict", "severity": "review", "message": "Different dates", "before": ["2026-04-02", "2026-06-01"], "after": "2026-04-02"}]
        property.review_status = "needs_review"
        observations = session.scalars(select(Observation).where(Observation.property_id == property_id))
        for observation in observations:
            observation.issues = [{**item, "severity": "review"} if item["field"] == "listed_date" and item["code"] == "ambiguous_date" else item for item in observation.issues]
        session.commit()
    database.engine.dispose()

    with TestClient(create_app(Database(url))) as client:
        property = client.get(f"/api/properties/{property_id}").json()
        assert property["review_status"] == "ready"
        assert property["version"] == version + 1
        assert property["observation_count"] == 3
        assert not any(tag["field"] == "listed_date" for tag in property["tags"])
        assert {candidate["value"] for candidate in property["evidence"]["listed_date"]["candidates"]} == {None, "2026-04-02", "2026-06-01"}
        assert all(item["severity"] == "info" for observation in property["observations"] for item in observation["issues"] if item["field"] == "listed_date")
        assert any(event["action"] == "policy_updated" for event in property["audit"])
        assert client.get("/api/dashboard").json()["needs_review"] == 0

    with TestClient(create_app(Database(url))) as client:
        assert client.get(f"/api/properties/{property_id}").json()["version"] == version + 1


def test_review_policy_consolidates_existing_field_flags(tmp_path):
    url = f"sqlite:///{tmp_path / 'review-priority.sqlite3'}"
    with TestClient(create_app(Database(url))) as client:
        assert upload(client, b"address,city,state,source,list_price\n1525 Hickory Ln,Fort Worth,TX,Manual entry,12\n").status_code == 200
        property = next(item for item in client.get("/api/properties").json() if item["values"]["address"] == "1525 Hickory Ln")
        assert property["review_tag_count"] == 1
        assert property["tags"][0]["code"] == "suspicious"
        property_id = property["id"]
        version = property["version"]

    database = Database(url)
    with database.Session() as session:
        property = session.get(Property, property_id)
        property.tags = [
            {"field": "list_price", "code": "conflict", "severity": "review", "message": "Two prices reported.", "before": [12, 156000], "after": 156000},
            {"field": "list_price", "code": "suspicious", "severity": "review", "message": "Outlier excluded.", "before": None, "after": 156000},
        ]
        session.commit()
    database.engine.dispose()

    with TestClient(create_app(Database(url))) as client:
        property = client.get(f"/api/properties/{property_id}").json()
        assert property["version"] == version + 1
        assert property["review_status"] == "needs_review"
        assert property["review_tag_count"] == 1
        assert property["tags"][0]["code"] == "suspicious"
        assert property["tags"][0]["message"] == "Outlier excluded. Two prices reported."
        assert any(candidate["value"] == 12 for candidate in property["evidence"]["list_price"]["candidates"])
        assert any(event["action"] == "policy_updated" for event in property["audit"])

    with TestClient(create_app(Database(url))) as client:
        assert client.get(f"/api/properties/{property_id}").json()["version"] == version + 1


def test_source_selections_save_verified_provenance_and_survive_imports(tmp_path):
    url = f"sqlite:///{tmp_path / 'source-selection.sqlite3'}"
    with TestClient(create_app(Database(url))) as client:
        assert client.post("/api/imports/sample").status_code == 200
        properties = client.get("/api/properties").json()
        property = next(item for item in properties if item["values"]["address"] == "4347 Ash Ave")
        detail = client.get(f"/api/properties/{property['id']}").json()
        price_source = next(record for record in detail["observations"] if record["raw"].get("record_id") == "R0058")
        area_source = next(record for record in detail["observations"] if record["raw"].get("record_id") == "R0056")
        unrelated = next(item for item in properties if item["id"] != property["id"])["record_refs"][0]
        endpoint = f"/api/properties/{property['id']}/review"
        invalid = client.post(endpoint, json={"action": "edit", "version": property["version"], "source_selections": {"list_price": unrelated["observation_id"]}})
        assert invalid.status_code == 422

        response = client.post(endpoint, json={"action": "edit", "version": property["version"], "source_selections": {"list_price": price_source["id"], "sqft": area_source["id"]}, "note": "Verified both source records"})
        assert response.status_code == 200
        merged = response.json()
        assert merged["values"]["list_price"] == 341000
        assert merged["values"]["sqft"] == 2917
        assert merged["review_status"] == "approved"
        assert merged["overrides"]["list_price"]["source_observation_id"] == price_source["id"]
        assert merged["overrides"]["list_price"]["source_record_id"] == "R0058"
        assert merged["overrides"]["sqft"]["source_record_id"] == "R0056"
        assert {event["field"] for event in merged["audit"] if event["action"] == "selected_source"} == {"list_price", "sqft"}
        assert client.post(endpoint, json={"action": "edit", "version": property["version"], "source_selections": {"list_price": price_source["id"]}}).status_code == 409

    with TestClient(create_app(Database(url))) as client:
        additional = b"address,city,state,source,list_price\n4347 Ash Ave,Indianapolis,IN,County Records,350000\n"
        assert upload(client, additional).status_code == 200
        current = client.get(f"/api/properties/{property['id']}").json()
        assert current["values"]["list_price"] == 341000
        assert current["overrides"]["list_price"]["source_record_id"] == "R0058"


def test_rollback_archives_evidence_and_reopens_reviews(tmp_path):
    url = f"sqlite:///{tmp_path / 'rollback.sqlite3'}"
    with TestClient(create_app(Database(url))) as client:
        baseline = client.get("/api/properties").json()
        baseline_by_address = {item["values"]["address"]: item for item in baseline}
        hickory = baseline_by_address["1525 Hickory Ln"]
        hickory_path = f"/api/properties/{hickory['id']}"
        response = client.post(f"{hickory_path}/review", json={
            "action": "edit", "version": hickory["version"], "edits": {"baths": "4"}, "note": "Verified before import",
        })
        assert response.status_code == 200

        sample = client.post("/api/imports/sample").json()
        path = f"/api/imports/{sample['id']}"
        properties = client.get("/api/properties").json()
        added = next(item for item in properties if item["values"]["address"] not in baseline_by_address)
        ash = baseline_by_address["4347 Ash Ave"]
        ash_path = f"/api/properties/{ash['id']}"
        detail = client.get(ash_path).json()
        source = next(row for row in detail["observations"] if row["raw"].get("record_id") == "R0058")
        response = client.post(f"{ash_path}/review", json={
            "action": "edit", "version": detail["version"], "edits": {"beds": "5"},
            "source_selections": {"list_price": source["id"]}, "note": "Verified using the sample",
        })
        assert response.status_code == 200
        preview = client.get(f"{path}/rollback").json()
        assert preview["properties_removed"] == 90
        assert preview["properties_recalculated"] == 30
        assert preview["reviews_reopened"] == 1
        result = client.post(f"{path}/rollback", json={"version": preview["version"]})
        assert result.status_code == 200
        assert result.json()["observations_removed"] == 187
        assert client.get(f"/api/properties/{added['id']}").status_code == 404
        assert client.get(f"{path}/archived-records").json()["total"] == 187
        assert len(client.get(f"{path}/archived-records?offset=150").json()["rows"]) == 37
        approved = client.get(hickory_path).json()
        assert approved["review_status"] == "approved"
        assert approved["review_note"] == "Verified before import"
        assert approved["values"]["baths"] == 4
        detail = client.get(ash_path).json()
        assert detail["review_status"] == "needs_review"
        assert detail["values"]["beds"] == 5
        assert detail["values"]["list_price"] == ash["values"]["list_price"]
        assert "list_price" not in detail["overrides"]
        assert {row["batch_id"] for row in detail["observations"]} == {baseline[0]["record_refs"][0]["batch_id"]}
        assert any(event["action"] == "import_rolled_back" for event in detail["audit"])
        ready = list(csv.DictReader(io.StringIO(client.get("/api/export.csv?reviewed_only=true").text)))
        assert len(ready) == 29
        assert all(row["property_id"] != str(ash["id"]) for row in ready)

    with TestClient(create_app(Database(url))) as client:
        data = client.get("/api/dashboard").json()
        assert (data["properties"], data["observations"]) == (30, 30)
        assert data["imports"][0]["rolled_back_at"]
        reimport = client.post("/api/imports/sample").json()
        assert reimport["id"] != sample["id"] and not reimport["repeat_upload"]
        assert reimport["new_properties"] == 90
        assert client.get(f"/api/properties/{added['id']}").status_code == 200


def test_rollback_protects_baseline_and_rechecks_preview(tmp_path):
    url = f"sqlite:///{tmp_path / 'rollback-conflicts.sqlite3'}"
    with TestClient(create_app(Database(url))) as client:
        baseline = client.get("/api/dashboard").json()["imports"][0]
        assert client.get(f"/api/imports/{baseline['id']}/rollback").status_code == 409
        first = upload(client, b"address,city,state,source,list_price\n1525 Hickory Ln,Fort Worth,TX,Partner Feed,160000\n").json()
        path = f"/api/imports/{first['id']}/rollback"
        preview = client.get(path).json()
        property = next(item for item in client.get("/api/properties").json() if item["values"]["address"] == "1525 Hickory Ln")
        result = client.post(f"/api/properties/{property['id']}/review", json={"action": "approve", "version": property["version"]})
        assert result.status_code == 200
        assert client.post(path, json={"version": preview["version"]}).status_code == 409
        preview = client.get(path).json()
        assert preview["reviews_reopened"] == 1

        second = upload(client, b"address,city,state,source,list_price\n1525 Hickory Ln,Fort Worth,TX,Partner Feed,161000\n").json()
        assert client.post(path, json={"version": preview["version"]}).status_code == 409
        second_path = f"/api/imports/{second['id']}/rollback"
        second_preview = client.get(second_path).json()
        assert client.post(second_path, json={"version": second_preview["version"]}).status_code == 200
        preview = client.get(path).json()
        assert client.post(path, json={"version": preview["version"]}).status_code == 200
        assert client.post(path, json={"version": preview["version"]}).status_code == 409


def test_rollback_ignores_later_baseline_batch_and_skips_empty_reseed(tmp_path):
    url = f"sqlite:///{tmp_path / 'rollback-baseline-after.sqlite3'}"
    with TestClient(create_app(Database(url))) as client:
        uploaded = upload(client, b"address,city,state,source,list_price\n1525 Hickory Ln,Fort Worth,TX,Partner Feed,160000\n").json()
        # Re-seeding the baseline CSV with different line endings should not add a duplicate baseline batch.
        baseline_bytes = (ROOT / "data" / "properties.csv").read_bytes().replace(b"\n", b"\r\n")
        database = Database(url)
        with database.Session() as session:
            reseed = import_csv(session, "properties.csv", baseline_bytes, baseline=True)
            assert reseed["repeat_upload"] is True
            # Simulate an existing DB that already has a second protected baseline batch after the user import.
            session.add(ImportBatch(
                filename="properties.csv",
                fingerprint="legacy-reseed-fingerprint",
                report={"baseline": True, "records_received": 30, "new_observations": 0, "already_seen": 30,
                        "quarantined": 0, "new_properties": 0, "updated_properties": 0, "merged_observations": 0,
                        "fields_inferred": 0, "properties_needing_review": 0, "before": {}, "after": {}},
            ))
            session.commit()
        database.engine.dispose()

        imports = client.get("/api/dashboard").json()["imports"]
        by_id = {item["id"]: item for item in imports}
        extra_baseline = imports[0]
        assert extra_baseline["baseline"] is True
        assert extra_baseline["can_rollback"] is False
        assert by_id[uploaded["id"]]["can_rollback"] is True

        assert client.get(f"/api/imports/{extra_baseline['id']}/rollback").status_code == 409
        preview = client.get(f"/api/imports/{uploaded['id']}/rollback")
        assert preview.status_code == 200
        assert preview.json()["observations_removed"] == 1
        executed = client.post(f"/api/imports/{uploaded['id']}/rollback", json={"version": preview.json()["version"]})
        assert executed.status_code == 200
        assert executed.json()["observations_removed"] == 1
