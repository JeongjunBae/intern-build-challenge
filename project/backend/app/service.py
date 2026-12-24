"""Application transactions for cumulative imports, review, reporting and export."""

from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path

from sqlalchemy import select

from .models import AuditEvent, ImportBatch, Observation, Property, lock_writes, now
from .rules import FIELDS, IDENTITY_FIELDS, SOURCE_WEIGHTS, consolidate_review_tags, issue, normalize_row, parse_field, reconcile

MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000


class ImportError(ValueError):
    pass


class ReviewError(ValueError):
    pass


class StaleReviewError(ReviewError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def parse_csv(data):
    if len(data) > MAX_CSV_BYTES:
        raise ImportError("The CSV must be 5 MB or smaller.")
    try:
        reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
        if not reader.fieldnames:
            raise ImportError("The CSV has no header.")
        columns = [column.strip().lower() for column in reader.fieldnames]
        if len(set(columns)) != len(columns) or "" in columns:
            raise ImportError("The CSV has duplicate or empty column names.")
        if not set(IDENTITY_FIELDS).issubset(columns):
            raise ImportError("The CSV must contain address, city and state columns.")
        reader.fieldnames = columns
        rows = []
        for row in reader:
            if None in row:
                raise ImportError(f"Row {reader.line_num} contains more cells than the header.")
            rows.append({key: value or "" for key, value in row.items()})
            if len(rows) > MAX_ROWS:
                raise ImportError(f"The CSV must contain at most {MAX_ROWS:,} records.")
        if not rows:
            raise ImportError("The CSV does not contain any records.")
        return rows
    except (UnicodeDecodeError, csv.Error) as exc:
        raise ImportError("Could not read the CSV. Use a UTF-8, comma-separated file.") from exc


def add_event(session, property, action, reason, *, actor="system", batch_id=None, field=None, before=None, after=None):
    session.add(AuditEvent(property_id=property.id, batch_id=batch_id, actor=actor, action=action, field=field, before=before, after=after, reason=reason))


def apply_review_tag_policy(session):
    """Update existing catalogs to the current field-level review policy."""
    lock_writes(session)
    for observation in session.scalars(select(Observation)):
        issues = [
            {**item, "severity": "info"} if item["field"] == "listed_date" and item["severity"] == "review" else item
            for item in observation.issues
        ]
        if issues != observation.issues:
            observation.issues = issues

    for property in session.scalars(select(Property)):
        original_tags = property.tags
        filtered = [tag for tag in original_tags if tag["field"] != "listed_date" or tag["code"] == "reviewer_override"]
        tags = consolidate_review_tags(filtered)
        if tags == original_tags:
            continue
        before_status = property.review_status
        property.tags = tags
        if before_status == "needs_review" and not any(tag["severity"] == "review" for tag in tags):
            property.review_status = "ready"
        property.version += 1
        property.updated_at = now()
        reasons = []
        if filtered != tags:
            reasons.append("Retained the strongest review issue for each field and combined its supporting explanations.")
        if filtered != original_tags:
            reasons.append("Listing dates are source-specific evidence; removed automatic listing-date review tags.")
        add_event(session, property, "policy_updated", " ".join(reasons), before=before_status, after=property.review_status)
    session.commit()


def counted_input_issues(issues):
    return (item["code"] for item in issues if item["severity"] == "review" or item["code"] == "normalized")


def apply_overrides(values, tags, evidence, overrides):
    for field, override in overrides.items():
        if field not in FIELDS:
            continue
        automatic = values[field]
        values[field] = override["value"]
        evidence[field] = {**evidence[field], "override": override}
        for tag in tags:
            if tag["field"] == field:
                tag["after"] = override["value"]
        origin = f" from {override['source']} record {override['source_record_id']}" if override.get("source_observation_id") else ""
        tags.append(issue(field, "reviewer_override", f"Reviewer selected {override['value']}{origin}. Automatic candidate was {automatic}. {override['note']}", automatic, override["value"], "info"))
    return values, tags, evidence


def baseline_ids(session):
    return {batch.id for batch in session.scalars(select(ImportBatch)) if batch.report.get("baseline")}


def reconcile_property(session, property, batch, baseline_batch_ids):
    observations = list(session.scalars(select(Observation).where(Observation.property_id == property.id).order_by(Observation.id)))
    previous_values = property.values or {}
    previous_status = property.review_status
    previous_automatic = {field: details["value"] for field, details in property.evidence.items()}
    values, tags, evidence = reconcile(observations, previous_automatic, baseline_batch_ids)
    values, tags, evidence = apply_overrides(values, tags, evidence, property.overrides)
    property.values = values
    property.tags = tags
    property.evidence = evidence
    property.sources = sorted({observation.source for observation in observations})
    property.observation_count = len(observations)
    property.updated_at = now()
    property.version += 1
    has_review = any(tag["severity"] == "review" for tag in tags)
    if previous_status != "rejected":
        property.review_status = "needs_review" if has_review else ("approved" if previous_status == "approved" else "ready")
        if property.review_status == "needs_review" and previous_status == "approved":
            property.review_note = None
    for field, value in values.items():
        before = previous_values.get(field)
        if before != value or field not in previous_values:
            details = evidence.get(field)
            if details:
                reason = f"{details['method'].replace('_', ' ').capitalize()}; {details['total_weight']} total voting weight."
                if field in property.overrides:
                    reason = "Retained an explicit reviewer override."
            else:
                reason = "Canonical identity derived from normalized address, city and state."
            add_event(session, property, "reconciled", reason, batch_id=batch.id, field=field, before=before, after=value)
    add_event(session, property, "evidence_imported", f"Reconciled {len(observations)} stored observations; {sum(tag['severity'] == 'review' for tag in tags)} review tags.", batch_id=batch.id, before=previous_status, after=property.review_status)
    return observations


def import_csv(session, filename, data, *, baseline=False):
    rows = parse_csv(data)
    lock_writes(session)
    fingerprint = digest(data)
    existing = session.scalar(select(ImportBatch).where(ImportBatch.fingerprint == fingerprint))
    if existing:
        return {**batch_summary(existing), "repeat_upload": True}

    batch = ImportBatch(filename=Path(filename or "properties.csv").name[:255], fingerprint=fingerprint, report={"baseline": baseline})
    session.add(batch)
    session.flush()
    baseline_batch_ids = baseline_ids(session)
    affected = {}
    new_properties = set()
    before = Counter()
    new_observations = already_seen = quarantined = 0
    for raw in rows:
        row_hash = digest(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode())
        if session.scalar(select(Observation.id).where(Observation.fingerprint == row_hash)) is not None:
            already_seen += 1
            before["duplicate"] += 1
            continue
        normalized = normalize_row(raw)
        key = normalized["key"]
        property = None
        if key:
            property = affected.get(key) or session.scalar(select(Property).where(Property.identity_key == key))
            if property is None:
                property = Property(identity_key=key, values={}, tags=[], evidence={}, overrides={}, sources=[], observation_count=0, review_status="ready", version=0)
                session.add(property)
                session.flush()
                new_properties.add(property.id)
            affected[key] = property
        else:
            quarantined += 1
            before.update(counted_input_issues(normalized["issues"]))
        session.add(Observation(batch_id=batch.id, property_id=property.id if property else None, fingerprint=row_hash, source=normalized["source"][:120], raw=raw, values=normalized["values"], issues=normalized["issues"]))
        new_observations += 1
    session.flush()

    after = Counter()
    inferred = 0
    for property in affected.values():
        observations = reconcile_property(session, property, batch, baseline_batch_ids)
        for observation in observations:
            before.update(counted_input_issues(observation.issues))
        before["duplicate"] += len(observations) - 1
        for tag in property.tags:
            if tag["severity"] == "review":
                after[tag["code"]] += 1
            if tag["code"] == "inferred":
                inferred += 1
        # Count conflicts and ties that require review across the affected property evidence.
        for code in ("conflict", "tie"):
            before[code] += sum(tag["code"] == code and tag["severity"] == "review" for tag in property.tags)
    report = {
        "baseline": baseline,
        "records_received": len(rows), "new_observations": new_observations,
        "already_seen": already_seen, "quarantined": quarantined,
        "new_properties": len(new_properties), "updated_properties": len(affected) - len(new_properties),
        "merged_observations": new_observations - quarantined - len(new_properties),
        "fields_inferred": inferred, "properties_needing_review": sum(property.review_status == "needs_review" for property in affected.values()),
        "before": dict(before), "after": dict(after),
    }
    batch.report = report
    session.commit()
    return {**batch_summary(batch), "repeat_upload": False}


def review_property(session, property_id, *, action, version, edits, note, source_selections=None):
    lock_writes(session)
    property = session.get(Property, property_id)
    if property is None:
        return None
    if property.version != version:
        raise StaleReviewError("This record changed while you were reviewing it. Refresh and review the latest evidence.")
    source_selections = source_selections or {}
    if source_selections and action != "edit":
        raise ReviewError("Source selections require an edit action.")
    before_status = property.review_status
    if action == "edit":
        if not edits and not source_selections:
            raise ReviewError("Choose at least one field to edit.")
        if set(edits).intersection(source_selections):
            raise ReviewError("Choose either a manual value or a source record for each field.")
        observations = list(session.scalars(select(Observation).where(Observation.property_id == property.id).order_by(Observation.id)))
        observations_by_id = {observation.id: observation for observation in observations}
        overrides = dict(property.overrides)
        chosen_values = dict(edits)
        origins = {}
        for field, observation_id in source_selections.items():
            if field not in FIELDS:
                raise ReviewError(f"{field} cannot be edited. Property identity is established by imported address evidence.")
            observation = observations_by_id.get(observation_id)
            if observation is None or field not in observation.raw or observation.values.get(field) is None:
                raise ReviewError(f"Choose a usable {FIELDS[field].label.lower()} from a source record matched to this property.")
            chosen_values[field] = observation.values[field]
            origins[field] = {
                "source_observation_id": observation.id,
                "source_record_id": observation.raw.get("record_id") or observation.raw.get("id") or f"Row {observation.id}",
                "source": observation.source,
                "source_batch_id": observation.batch_id,
            }
        for field, raw in chosen_values.items():
            if field not in FIELDS:
                raise ReviewError(f"{field} cannot be edited. Property identity is established by imported address evidence.")
            value, problems = parse_field(field, raw)
            if any(item["code"] == "invalid" for item in problems):
                raise ReviewError(f"{FIELDS[field].label} has an invalid value.")
            origin = origins.get(field)
            overrides[field] = {"value": value, "note": note or "Verified by reviewer.", "at": now().isoformat(), **(origin or {})}
            if origin:
                reason = f"Reviewer selected {FIELDS[field].label.lower()} from {origin['source']} record {origin['source_record_id']} (observation #{origin['source_observation_id']}). {note}".strip()
                add_event(session, property, "selected_source", reason, actor="reviewer", batch_id=origin["source_batch_id"], field=field, before=property.values.get(field), after=value)
            elif property.values.get(field) != value:
                add_event(session, property, "edited", note or "Reviewer corrected the field.", actor="reviewer", field=field, before=property.values.get(field), after=value)
        property.overrides = overrides
        automatic = {field: details["value"] for field, details in property.evidence.items()}
        values, tags, evidence = reconcile(observations, automatic, baseline_ids(session))
        property.values, property.tags, property.evidence = apply_overrides(values, tags, evidence, overrides)
    property.review_status = "rejected" if action == "reject" else "approved"
    property.review_note = note or None
    property.version += 1
    property.updated_at = now()
    add_event(session, property, action, note or f"Reviewer { 'rejected' if action == 'reject' else 'approved' } the record.", actor="reviewer", before=before_status, after=property.review_status)
    session.commit()
    return property


def batch_summary(batch):
    return {"id": batch.id, "filename": batch.filename, "created_at": batch.created_at.isoformat(), **batch.report}


def observation_ref(observation):
    return {
        "observation_id": observation.id,
        "batch_id": observation.batch_id,
        "record_id": observation.raw.get("record_id") or observation.raw.get("id") or None,
        "source": observation.source,
        "address": observation.raw.get("address"),
        "city": observation.raw.get("city"),
        "state": observation.raw.get("state"),
    }


def property_summary(property, record_refs):
    tags = [tag for tag in property.tags if tag["severity"] == "review"]
    provenance = {
        field: [{"record_id": candidate["record_id"], "source": candidate["source"], "raw_value": candidate["raw_value"]} for candidate in property.evidence.get(field, {}).get("candidates", [])]
        for field in ("zip", "list_price", "beds", "baths", "sqft")
    }
    return {"id": property.id, "values": property.values, "provenance": provenance, "record_refs": record_refs, "review_status": property.review_status, "review_note": property.review_note, "sources": property.sources, "observation_count": property.observation_count, "tags": property.tags, "review_tag_count": len(tags), "version": property.version, "updated_at": property.updated_at.isoformat()}


def list_properties(session):
    refs_by_property = defaultdict(list)
    observations = session.execute(
        select(Observation.property_id, Observation.id, Observation.batch_id, Observation.source, Observation.raw)
        .where(Observation.property_id.is_not(None)).order_by(Observation.id)
    )
    for observation in observations:
        refs_by_property[observation.property_id].append(observation_ref(observation))
    return [property_summary(property, refs_by_property[property.id]) for property in session.scalars(select(Property).order_by(Property.id))]


def observation_summary(observation):
    return {"id": observation.id, "batch_id": observation.batch_id, "source": observation.source, "raw": observation.raw, "values": observation.values, "issues": observation.issues}


def event_summary(event):
    return {"id": event.id, "batch_id": event.batch_id, "actor": event.actor, "action": event.action, "field": event.field, "before": event.before, "after": event.after, "reason": event.reason, "created_at": event.created_at.isoformat()}


def property_detail(session, property):
    observations = list(session.scalars(select(Observation).where(Observation.property_id == property.id).order_by(Observation.id)))
    events = session.scalars(select(AuditEvent).where(AuditEvent.property_id == property.id).order_by(AuditEvent.id.desc()))
    return {**property_summary(property, [observation_ref(item) for item in observations]), "evidence": property.evidence, "overrides": property.overrides, "observations": [observation_summary(item) for item in observations], "audit": [event_summary(item) for item in events]}


def dashboard(session):
    properties = list(session.scalars(select(Property).order_by(Property.id)))
    batches = list(session.scalars(select(ImportBatch).order_by(ImportBatch.id.desc())))
    observations = list(session.scalars(select(Observation)))
    states = Counter(property.review_status for property in properties)
    source_stats = defaultdict(lambda: {"observations": 0, "flagged_rows": 0, "missing_fields": 0, "invalid_fields": 0})
    for observation in observations:
        stats = source_stats[observation.source]
        stats["observations"] += 1
        stats["flagged_rows"] += any(item["severity"] == "review" for item in observation.issues)
        stats["missing_fields"] += sum(item["code"] == "missing" and item["severity"] == "review" for item in observation.issues)
        stats["invalid_fields"] += sum(item["code"] in ("invalid", "invalid_identity") and item["severity"] == "review" for item in observation.issues)
    return {
        "properties": len(properties), "observations": len(observations), "quarantined": sum(item.property_id is None for item in observations),
        "needs_review": states["needs_review"], "ready": states["ready"] + states["approved"], "rejected": states["rejected"],
        "merged": sum(max(0, property.observation_count - 1) for property in properties),
        "imports": [batch_summary(batch) for batch in batches],
        "source_stats": [{"source": source, **stats, "weights": SOURCE_WEIGHTS.get(source, {"physical": 1, "listing": 1, "estimate": 1})} for source, stats in sorted(source_stats.items())],
    }


def safe_csv_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def export_csv(session, reviewed_only=False):
    properties = session.scalars(select(Property).where(Property.review_status != "rejected").order_by(Property.id))
    output = io.StringIO(newline="")
    columns = ["property_id", *IDENTITY_FIELDS, *FIELDS, "review_status", "sources", "observation_count", "review_tags", "tags"]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    for property in properties:
        if reviewed_only and property.review_status == "needs_review":
            continue
        review_tags = [tag for tag in property.tags if tag["severity"] == "review"]
        row = {"property_id": property.id, **property.values, "review_status": property.review_status, "sources": "; ".join(property.sources), "observation_count": property.observation_count, "review_tags": json.dumps(review_tags, ensure_ascii=False), "tags": json.dumps(property.tags, ensure_ascii=False)}
        writer.writerow({key: safe_csv_cell(value) for key, value in row.items()})
    return output.getvalue()
