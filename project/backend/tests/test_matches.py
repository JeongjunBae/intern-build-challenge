import csv
import io

from fastapi.testclient import TestClient

from app import jev
from app.main import create_app
from app.models import Database


def upload(client, *rows):
    content = "address,city,state,source,list_price\n" + "\n".join(rows) + "\n"
    response = client.post("/api/imports", files={"file": ("listings.csv", content, "text/csv")})
    assert response.status_code == 200
    return response.json()


def properties(client):
    return {item["values"]["address"]: item for item in client.get("/api/properties").json()}


def decide(client, match, action, keep_id=None):
    return client.post(f"/api/matches/{match['id']}/review", json={
        "action": action, "keep_id": keep_id, "left_version": match["left"]["version"],
        "right_version": match["right"]["version"], "note": "Checked the original addresses",
    })


def undo(client, batch):
    path = f"/api/imports/{batch['id']}/rollback"
    preview = client.get(path).json()
    response = client.post(path, json={"version": preview["version"]})
    assert response.status_code == 200, response.text
    return response.json()


def test_jev_shortlist_confirmation_alias_and_rollback(tmp_path, monkeypatch):
    monkeypatch.setenv("JEV_API_KEY", "test-key")
    monkeypatch.setenv("JEV_MODEL", "jev-latest")
    scored = []

    def score(pairs, *, api_key, model):
        assert api_key == "test-key" and model == "jev-latest"
        assert list(pairs.values())[0]["left"]["address"] == "1525 Hickory Ln"
        assert {pair["right"]["address"] for pair in pairs.values()} == {"1525 Hikkory Ln"}
        scored.extend(pairs)
        return {key: (0.92, "jev-resolved-test") for key in pairs}

    monkeypatch.setattr(jev, "score_pairs", score)
    url = f"sqlite:///{tmp_path / 'confirmed-match.sqlite3'}"
    with TestClient(create_app(Database(url))) as client:
        original = properties(client)["1525 Hickory Ln"]
        initial = upload(client,
                         "1525 Hikkory Ln,Fort Worth,TX,County Records,156000",
                         "1526 Hickory Ln,Fort Worth,TX,County Records,156000",
                         "1525 Hickory Ln Unit 3,Fort Worth,TX,County Records,156000")
        assert client.get("/api/matches").json() == []
        assert client.post("/api/matches/scan").json()["scored_by_jev"] == 1
        match, = client.get("/api/matches").json()
        assert match["probability"] == 0.92 and match["model"] == "jev-resolved-test"
        assert client.post("/api/matches/scan").json()["scanned"] == 0
        assert len(scored) == 1
        ready = list(csv.DictReader(io.StringIO(client.get("/api/export.csv?reviewed_only=true").text)))
        assert not {"1525 Hickory Ln", "1525 Hikkory Ln"}.intersection(row["address"] for row in ready)
        assert decide(client, match, "merge").status_code == 409
        kept_id = match["right"]["id"]
        assert decide(client, match, "merge", kept_id).status_code == 200
        assert "1525 Hickory Ln" not in properties(client)
        detail = client.get(f"/api/properties/{kept_id}").json()
        assert detail["values"]["address"] == "1525 Hikkory Ln"
        assert {row["raw"]["address"] for row in detail["observations"]} == {"1525 Hickory Ln", "1525 Hikkory Ln"}
        assert any(event["action"] == "duplicate_match_confirmed" for event in detail["audit"])
        assert decide(client, match, "merge", kept_id).status_code == 409

        later = upload(client, "1525 Hickory Ln,Fort Worth,TX,Partner Feed,170000")
        assert later["new_properties"] == 0 and later["updated_properties"] == 1
        assert properties(client)["1525 Hikkory Ln"]["observation_count"] == 3
        assert undo(client, later)["matches_reopened"] == 0
        assert properties(client)["1525 Hikkory Ln"]["observation_count"] == 2
        rollback = undo(client, initial)
        assert rollback["matches_reopened"] == rollback["properties_restored"] == 1
        assert properties(client)["1525 Hickory Ln"]["id"] == original["id"]
        assert "1525 Hikkory Ln" not in properties(client)

    with TestClient(create_app(Database(url))) as client:
        assert (client.get("/api/dashboard").json()["properties"], len(properties(client))) == (30, 30)


def test_fallback_and_dismissal_survive_refresh(tmp_path, monkeypatch):
    monkeypatch.setenv("JEV_API_KEY", "test-key")
    monkeypatch.setattr(jev, "score_pairs", lambda *args, **kwargs: {})
    url = f"sqlite:///{tmp_path / 'dismissed-match.sqlite3'}"
    with TestClient(create_app(Database(url))) as client:
        upload(client, "1525 Hikkory Ln,Fort Worth,TX,County Records,156000")
        assert client.post("/api/matches/scan").json() == {"scanned": 1, "scored_by_jev": 0, "jev_available": True}
        match, = client.get("/api/matches").json()
        assert match["model"] is None and match["address_similarity"] >= 0.9
        left = match["left"]
        approved = client.post(f"/api/properties/{left['id']}/review", json={"action": "approve", "version": left["version"]})
        assert approved.status_code == 200
        assert decide(client, match, "dismiss").status_code == 409
        assert client.post("/api/matches/scan").json()["scanned"] == 1
        match, = client.get("/api/matches").json()
        assert decide(client, match, "dismiss").status_code == 200

    with TestClient(create_app(Database(url))) as client:
        upload(client, "1525 Hikkory Ln,Fort Worth,TX,County Records,155000")
        assert client.post("/api/matches/scan").json()["scanned"] == 0
        assert client.get("/api/matches").json() == []


def test_rollback_reopens_match_between_two_surviving_properties(tmp_path, monkeypatch):
    monkeypatch.delenv("JEV_API_KEY", raising=False)
    with TestClient(create_app(Database(f"sqlite:///{tmp_path / 'reopened-match.sqlite3'}"))) as client:
        upload(client, "1525 Hikkory Ln,Fort Worth,TX,County Records,156000")
        later = upload(client, "1525 Hikkory Ln,Fort Worth,TX,Partner Feed,157000")
        assert client.post("/api/matches/scan").json()["scanned"] == 1
        match, = client.get("/api/matches").json()
        assert decide(client, match, "merge", match["left"]["id"]).status_code == 200
        rollback = undo(client, later)
        assert rollback["matches_reopened"] == rollback["properties_restored"] == 1
        reopened, = client.get("/api/matches").json()
        assert reopened["id"] == match["id"] and reopened["status"] == "reopened"
        assert reopened["left"]["observation_count"] == reopened["right"]["observation_count"] == 1
        assert decide(client, reopened, "merge", reopened["left"]["id"]).status_code == 200
