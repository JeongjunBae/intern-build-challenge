from types import SimpleNamespace

from app.rules import normalize_row, parse_field, reconcile_field, weighted_choice


def observation(identifier, source, price, batch=1):
    raw = {"address": "1525 Hickory Lane", "city": "FORT WORTH", "state": "tx", "source": source, "list_price": price, "record_id": str(identifier)}
    normalized = normalize_row(raw)
    return SimpleNamespace(id=identifier, raw=raw, values=normalized["values"], issues=normalized["issues"], source=normalized["source"], batch_id=batch)


def test_address_identity_preserves_units_and_ignores_unreliable_ids():
    first = normalize_row({"address": "1525 Hickory Lane Apt 2", "city": "Ft Worth", "state": "tx", "id": "P118"})
    second = normalize_row({"address": "1525 HICKORY LN #2", "city": "FORT WORTH ", "state": "TX", "id": "P006"})
    third = normalize_row({"address": "1525 Hickory Ln Apt 3", "city": "Fort Worth", "state": "TX", "id": "P118"})
    assert first["key"] == second["key"]
    assert first["key"] != third["key"]
    assert normalize_row({"address": "", "city": "Fort Worth", "state": "TX"})["key"] is None


def test_parse_currency_square_feet_zip_and_ambiguous_date():
    assert parse_field("list_price", "$144,000.0")[0] == 144000
    assert parse_field("sqft", "1,575 sqft")[0] == 1575
    assert parse_field("zip", "02101-1234")[0] == "02101"
    assert parse_field("zip", "7523")[0] is None
    date, issues = parse_field("listed_date", "02-04-2026")
    assert date == "2026-04-02"
    assert any(item["code"] == "ambiguous_date" and item["severity"] == "info" for item in issues)
    assert parse_field("listed_date", "2026-02-30")[0] is None
    assert parse_field("beds", "2.5")[0] is None


def test_weighted_median_uses_observed_value_and_reports_tie():
    assert weighted_choice([(144000, 5), (1200, 3)], "weighted_median") == (144000, False)
    assert weighted_choice([(100, 1), (200, 1)], "weighted_median", previous=200) == (200, True)
    assert weighted_choice([], "weighted_mode") == (None, False)


def test_outliers_never_outvote_plausible_observations_and_sources_vote_once():
    observations = [observation(1, "Agent spreadsheet", "144000"), observation(2, "Legacy", "144000"), observation(3, "Partner Feed", "1200")]
    observations.extend(observation(identifier, "Partner feed", "1200") for identifier in range(4, 15))
    value, tags, evidence = reconcile_field("list_price", observations)
    assert value == 144000
    assert [tag["code"] for tag in tags if tag["severity"] == "review"] == ["suspicious"]
    assert "different values were reported" in tags[0]["message"]
    assert sum(candidate["weight"] > 0 for candidate in evidence["candidates"]) == 2
    assert all(candidate["weight"] == 0 for candidate in evidence["candidates"] if candidate["source"] == "Partner feed")


def test_suspicious_only_is_preserved_and_flagged():
    value, tags, _ = reconcile_field("list_price", [observation(1, "Partner feed", "12")])
    assert value == 12
    assert any(tag["code"] == "suspicious" and tag["severity"] == "review" for tag in tags)


def test_source_vote_is_capped_and_latest_batch_wins_for_that_source():
    observations = [observation(1, "County records", "144000"), observation(2, "Partner feed", "140000"), observation(3, "Partner feed", "150000", 2), observation(4, "Partner feed", "150000", 2)]
    value, tags, evidence = reconcile_field("list_price", observations)
    assert value == 150000
    assert sum(candidate["weight"] for candidate in evidence["candidates"] if candidate["source"] == "Partner feed") == 3
    assert any(tag["code"] == "conflict" for tag in tags)


def test_invalid_zip_takes_priority_over_missing():
    raw = {"address": "1525 Hickory Ln", "city": "Fort Worth", "state": "TX", "source": "Partner feed", "zip": "7523"}
    normalized = normalize_row(raw)
    observation = SimpleNamespace(id=1, raw=raw, values=normalized["values"], issues=normalized["issues"], source=normalized["source"], batch_id=1)
    value, tags, _ = reconcile_field("zip", [observation])
    assert value is None
    assert [tag["code"] for tag in tags] == ["invalid"]
    assert "No usable ZIP code".lower() in tags[0]["message"].lower()


def test_conflict_takes_priority_over_tied_vote():
    observations = [observation(1, "Partner feed", "140000"), observation(2, "Agent spreadsheet", "150000")]
    value, tags, _ = reconcile_field("list_price", observations)
    assert value == 140000
    assert [tag["code"] for tag in tags] == ["conflict"]
    assert "Source weights were tied" in tags[0]["message"]


def test_listing_dates_reconcile_by_normalized_value_and_keep_distinct_dates():
    observations = []
    for identifier, source, date in (
        (1, "Agent spreadsheet", "2026-04-15"),
        (2, "Partner feed", "2026/04/15"),
        (3, "County records", "15-04-2026"),
    ):
        raw = {"address": "1525 Hickory Ln", "city": "Fort Worth", "state": "TX", "source": source, "listed_date": date}
        normalized = normalize_row(raw)
        observations.append(SimpleNamespace(id=identifier, raw=raw, values=normalized["values"], issues=normalized["issues"], source=normalized["source"], batch_id=1))

    value, tags, evidence = reconcile_field("listed_date", observations)
    assert value == "2026-04-15"
    assert tags == []
    assert len(evidence["candidates"]) == 3

    different_date = {"address": "1525 Hickory Ln", "city": "Fort Worth", "state": "TX", "source": "Legacy", "listed_date": "2026-06-01"}
    normalized = normalize_row(different_date)
    observations.append(SimpleNamespace(id=4, raw=different_date, values=normalized["values"], issues=normalized["issues"], source=normalized["source"], batch_id=2))
    value, tags, evidence = reconcile_field("listed_date", observations)
    assert value == "2026-04-15"
    assert tags == []
    assert {candidate["value"] for candidate in evidence["candidates"]} == {"2026-04-15", "2026-06-01"}
    assert len(evidence["candidates"]) == 4
