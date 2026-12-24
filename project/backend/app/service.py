"""Application transactions for cumulative imports, review, reporting and export."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import csv
import hashlib
import io
import json
from pathlib import Path

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import aliased

from .models import AuditEvent, ImportBatch, ImportRollback, Observation, Property, PropertyMatch, lock_writes, now
from .rules import FIELDS, IDENTITY_FIELDS, SOURCE_WEIGHTS, consolidate_review_tags, issue, normalize_row, parse_field, reconcile

MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_ROWS = 10_000
ROLLBACK_REVIEW = "review_reopened"


class ImportError(ValueError):
    pass


class ReviewError(ValueError):
    pass


class StaleReviewError(ReviewError):
    pass


class RollbackConflict(ValueError):
    pass


@dataclass
class RollbackImpact:
    property: Property
    archive: bool
    lost_overrides: list[str]
    reopen_review: bool
    prior_status: str
    prior_note: str | None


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
    for observation in session.scalars(active_observations()):
        issues = [
            {**item, "severity": "info"} if item["field"] == "listed_date" and item["severity"] == "review" else item
            for item in observation.issues
        ]
        if issues != observation.issues:
            observation.issues = issues

    for property in session.scalars(select(Property).where(Property.observation_count > 0)):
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


def active_observations():
    return select(Observation).where(Observation.batch_id.not_in(select(ImportRollback.batch_id)))


def confirmed_matches(session):
    return list(session.scalars(select(PropertyMatch).where(PropertyMatch.status == "merged")))


def pending_matches(session):
    left, right = aliased(Property), aliased(Property)
    return list(session.execute(select(PropertyMatch, left, right)
        .join(left, left.id == PropertyMatch.left_id).join(right, right.id == PropertyMatch.right_id)
        .where(PropertyMatch.status.in_(("pending", "reopened")),
               left.observation_count > 0, right.observation_count > 0,
               left.review_status != "rejected", right.review_status != "rejected",
               left.version == PropertyMatch.left_version, right.version == PropertyMatch.right_version)))


def property_observations(session, property_id):
    match = session.scalar(select(PropertyMatch).where(PropertyMatch.status == "merged", PropertyMatch.kept_property_id == property_id))
    member_ids = [property_id, match.absorbed_id] if match else [property_id]
    return list(session.scalars(active_observations().where(Observation.property_id.in_(member_ids))
                                .order_by(Observation.property_id != property_id, Observation.id)))


def combined_overrides(session, property, observations):
    absorbed_id = next((row.property_id for row in observations if row.property_id != property.id), None)
    if absorbed_id is None:
        return property.overrides
    absorbed = session.get(Property, absorbed_id)
    return {**absorbed.overrides, **property.overrides}


def reconcile_property(session, property, batch, baseline_batch_ids, *, rolling_back=False):
    observations = property_observations(session, property.id)
    overrides = combined_overrides(session, property, observations)
    previous_values = property.values or {}
    previous_status = property.review_status
    previous_automatic = {} if rolling_back else {field: details["value"] for field, details in property.evidence.items()}
    values, tags, evidence = reconcile(observations, previous_automatic, baseline_batch_ids)
    values, tags, evidence = apply_overrides(values, tags, evidence, overrides)
    tags.extend(tag for tag in property.tags if tag["code"] == ROLLBACK_REVIEW)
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
                if field in overrides:
                    reason = "Retained an explicit reviewer override."
            else:
                reason = "Canonical identity derived from normalized address, city and state."
            add_event(session, property, "reconciled", reason, batch_id=batch.id if batch else None, field=field, before=before, after=value)
    if batch and not rolling_back:
        add_event(session, property, "evidence_imported", f"Reconciled {len(observations)} stored observations; {sum(tag['severity'] == 'review' for tag in tags)} review tags.", batch_id=batch.id, before=previous_status, after=property.review_status)
    return observations


def import_csv(session, filename, data, *, baseline=False):
    rows = parse_csv(data)
    lock_writes(session)
    fingerprint = digest(data)
    existing = session.scalar(select(ImportBatch).where(ImportBatch.fingerprint == fingerprint))
    if existing:
        return {**batch_summary(existing), "repeat_upload": True}
    if baseline:
        existing_baseline = next(
            (item for item in session.scalars(select(ImportBatch).order_by(ImportBatch.id.desc())) if item.report.get("baseline")),
            None,
        )
        if existing_baseline is not None:
            row_hashes = {digest(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode()) for raw in rows}
            seen_hashes = set(session.scalars(select(Observation.fingerprint).where(Observation.fingerprint.in_(row_hashes))))
            if row_hashes.issubset(seen_hashes):
                return {**batch_summary(existing_baseline), "repeat_upload": True}

    batch = ImportBatch(filename=Path(filename or "properties.csv").name[:255], fingerprint=fingerprint, report={"baseline": baseline})
    session.add(batch)
    session.flush()
    baseline_batch_ids = baseline_ids(session)
    affected = {}
    by_identity = {}
    alias_targets = {match.absorbed_id: match.kept_property_id for match in confirmed_matches(session)}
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
            property = by_identity.get(key) or session.scalar(select(Property).where(Property.identity_key == key))
            if property is None:
                property = Property(identity_key=key, values={}, tags=[], evidence={}, overrides={}, sources=[], observation_count=0, review_status="ready", version=0)
                session.add(property)
                session.flush()
            by_identity[key] = property
            target_id = alias_targets.get(property.id, property.id)
            target = property if target_id == property.id else session.get(Property, target_id)
            if target.observation_count == 0:
                new_properties.add(target.id)
            affected[target.id] = target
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


def latest_active_batch_id(session):
    batches = session.scalars(
        select(ImportBatch)
        .where(ImportBatch.id.not_in(select(ImportRollback.batch_id)))
        .order_by(ImportBatch.id.desc())
    )
    return next((batch.id for batch in batches if not batch.report.get("baseline")), None)


def rollback_plan(session, batch):
    if batch.report.get("baseline"):
        raise RollbackConflict("The initial catalog is protected.")
    if session.get(ImportRollback, batch.id) is not None:
        raise RollbackConflict("This import has already been rolled back.")
    if batch.id != latest_active_batch_id(session):
        raise RollbackConflict("Only the latest active import can be rolled back.")

    observations = list(session.scalars(select(Observation).where(Observation.batch_id == batch.id)))
    merges = confirmed_matches(session)
    reopened_matches = [match for match in merges if batch.id in match.support_batches]
    split_ids = {property_id for match in reopened_matches for property_id in (match.left_id, match.right_id)}
    alias_targets = {match.absorbed_id: match.kept_property_id for match in merges if batch.id not in match.support_batches}
    affected_ids = {alias_targets.get(row.property_id, row.property_id) for row in observations if row.property_id is not None} | split_ids
    properties = list(session.scalars(select(Property).where(Property.id.in_(affected_ids)).order_by(Property.id)))
    origin_ids = affected_ids | {alias_id for alias_id, target_id in alias_targets.items() if target_id in affected_ids}
    remaining = defaultdict(set)
    for row in session.execute(active_observations().with_only_columns(Observation.property_id, Observation.id).where(
        Observation.property_id.in_(origin_ids), Observation.batch_id != batch.id,
    )):
        remaining[alias_targets.get(row.property_id, row.property_id)].add(row.id)
    events = session.scalars(select(AuditEvent).where(AuditEvent.property_id.in_(affected_ids), or_(
        and_(AuditEvent.action == "evidence_imported", AuditEvent.batch_id == batch.id),
        and_(AuditEvent.actor == "reviewer", AuditEvent.action.in_(("approve", "edit", "reject"))),
    )).order_by(AuditEvent.id))
    imports, reviews = {}, {}
    for event in events:
        if event.action == "evidence_imported":
            imports[event.property_id] = event
        else:
            reviews[event.property_id] = event

    impacts = []
    for property in properties:
        import_event = imports.get(property.id)
        review = reviews.get(property.id)
        surviving_observations = remaining[property.id]
        lost_overrides = [field for field, override in property.overrides.items()
                          if override.get("source_observation_id") is not None and override["source_observation_id"] not in surviving_observations]
        archive = not surviving_observations
        reviewed_after_import = review and import_event and review.id > import_event.id
        reopen = not archive and (property.id in split_ids or bool(lost_overrides) or (reviewed_after_import and property.review_status in ("approved", "rejected")))
        prior_status = import_event.before if import_event else property.review_status
        prior_note = property.review_note
        if not reviewed_after_import and review and prior_status in ("approved", "rejected"):
            default_note = f"Reviewer {'rejected' if review.action == 'reject' else 'approved'} the record."
            prior_note = None if review.reason == default_note else review.reason
        impacts.append(RollbackImpact(property, archive, lost_overrides, bool(reopen), prior_status, prior_note))

    summary = {
        "version": digest(json.dumps([batch.id, [(property.id, property.version) for property in properties]]).encode()),
        "observations_removed": len(observations),
        "properties_removed": sum(item.archive and item.property.observation_count > 0 for item in impacts),
        "properties_recalculated": sum(not item.archive for item in impacts),
        "properties_restored": sum(not item.archive and item.property.observation_count == 0 for item in impacts),
        "reviews_reopened": sum(item.reopen_review for item in impacts),
        "matches_reopened": len(reopened_matches),
    }
    return summary, impacts, observations, reopened_matches


def preview_rollback(session, batch_id):
    lock_writes(session)
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        return None
    summary, _, _, _ = rollback_plan(session, batch)
    return summary


def rollback_import(session, batch_id, version):
    lock_writes(session)
    batch = session.get(ImportBatch, batch_id)
    if batch is None:
        return None
    summary, impacts, observations, reopened_matches = rollback_plan(session, batch)
    if summary.pop("version") != version:
        raise RollbackConflict("The catalog changed after this preview. Open a new preview to review the latest impact.")

    rollback = ImportRollback(batch_id=batch.id, fingerprint=batch.fingerprint, impact=summary)
    session.add(rollback)
    # Release the deduplication keys while retaining original raw evidence and import history.
    batch.fingerprint = f"archived:{batch.id}"
    for observation in observations:
        observation.fingerprint = f"archived:{observation.id}"
    for match in reopened_matches:
        match.status = "reopened"
        match.probability = match.model = match.requested_model = None
    session.flush()

    baseline_batch_ids = baseline_ids(session)
    for impact in impacts:
        property = impact.property
        previous_status = property.review_status
        for field in impact.lost_overrides:
            add_event(session, property, "source_override_removed", "The selected source is no longer part of this property's active evidence after rollback.",
                      batch_id=batch.id, field=field, before=property.overrides[field])
        property.overrides = {field: override for field, override in property.overrides.items() if field not in impact.lost_overrides}
        if impact.archive:
            property.observation_count = 0
            property.sources = []
            property.evidence = {}
            property.tags = []
            property.review_status = "ready"
            property.review_note = None
            property.version += 1
            property.updated_at = now()
            reason = "Archived the property because it has no remaining source observations."
        else:
            reconcile_property(session, property, batch, baseline_batch_ids, rolling_back=True)
            if impact.reopen_review:
                reason = "An import was rolled back after review. Confirm the remaining source evidence."
                property.tags = [tag for tag in property.tags if tag["code"] != ROLLBACK_REVIEW]
                property.tags = [*property.tags, issue("address", ROLLBACK_REVIEW, reason)]
                property.review_status = "needs_review"
                property.review_note = None
            elif any(tag["code"] == ROLLBACK_REVIEW for tag in property.tags):
                reason = "Recalculated the property from its remaining source observations."
                property.review_status = "needs_review"
                property.review_note = None
            else:
                reason = "Recalculated the property from its remaining source observations."
                if impact.prior_status in ("approved", "rejected"):
                    property.review_status = impact.prior_status
                    property.review_note = impact.prior_note
                else:
                    property.review_status = "needs_review" if any(tag["severity"] == "review" for tag in property.tags) else "ready"
                    property.review_note = None
        add_event(session, property, "import_rolled_back", reason, actor="reviewer", batch_id=batch.id,
                  before=previous_status, after="archived" if impact.archive else property.review_status)
    for match in reopened_matches:
        left, right = session.get(Property, match.left_id), session.get(Property, match.right_id)
        match.left_version, match.right_version = left.version, right.version
        add_event(session, left, "duplicate_match_reopened", "Rollback removed evidence used to confirm the merge.", batch_id=batch.id, before=match.kept_property_id, after=match.id)
        add_event(session, right, "duplicate_match_reopened", "Rollback removed evidence used to confirm the merge.", batch_id=batch.id, before=match.kept_property_id, after=match.id)
    session.commit()
    return {"batch_id": batch.id, "rolled_back_at": rollback.created_at.isoformat(), **rollback.impact}


def review_property(session, property_id, *, action, version, edits, note, source_selections=None):
    lock_writes(session)
    property = session.get(Property, property_id)
    if property is None or property.observation_count == 0:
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
        observations = property_observations(session, property.id)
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
        property.values, property.tags, property.evidence = apply_overrides(values, tags, evidence, combined_overrides(session, property, observations))
    property.tags = [tag for tag in property.tags if tag["code"] != ROLLBACK_REVIEW]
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
    alias_targets = {match.absorbed_id: match.kept_property_id for match in confirmed_matches(session)}
    observations = session.execute(
        active_observations().with_only_columns(Observation.property_id, Observation.id, Observation.batch_id, Observation.source, Observation.raw)
        .where(Observation.property_id.is_not(None)).order_by(Observation.id)
    )
    for observation in observations:
        target_id = alias_targets.get(observation.property_id, observation.property_id)
        refs_by_property[target_id].append(observation_ref(observation))
    properties = session.scalars(select(Property).where(Property.observation_count > 0).order_by(Property.id))
    return [property_summary(property, refs_by_property[property.id]) for property in properties]


def observation_summary(observation):
    return {"id": observation.id, "batch_id": observation.batch_id, "source": observation.source, "raw": observation.raw, "values": observation.values, "issues": observation.issues}


def event_summary(event):
    return {"id": event.id, "batch_id": event.batch_id, "actor": event.actor, "action": event.action, "field": event.field, "before": event.before, "after": event.after, "reason": event.reason, "created_at": event.created_at.isoformat()}


def property_detail(session, property):
    observations = property_observations(session, property.id)
    events = session.scalars(select(AuditEvent).where(AuditEvent.property_id == property.id).order_by(AuditEvent.id.desc()))
    return {**property_summary(property, [observation_ref(item) for item in observations]), "evidence": property.evidence, "overrides": combined_overrides(session, property, observations), "observations": [observation_summary(item) for item in observations], "audit": [event_summary(item) for item in events]}


def dashboard(session):
    properties = list(session.scalars(select(Property).where(Property.observation_count > 0).order_by(Property.id)))
    batches = list(session.scalars(select(ImportBatch).order_by(ImportBatch.id.desc())))
    rollbacks = {rollback.batch_id: rollback for rollback in session.scalars(select(ImportRollback))}
    latest_active = next((batch.id for batch in batches if batch.id not in rollbacks and not batch.report.get("baseline")), None)
    observations = list(session.scalars(active_observations()))
    states = Counter(property.review_status for property in properties)
    awaiting_match = {property_id for match, _, _ in pending_matches(session) for property_id in (match.left_id, match.right_id)}
    source_stats = defaultdict(lambda: {"observations": 0, "flagged_rows": 0, "missing_fields": 0, "invalid_fields": 0})
    for observation in observations:
        stats = source_stats[observation.source]
        stats["observations"] += 1
        stats["flagged_rows"] += any(item["severity"] == "review" for item in observation.issues)
        stats["missing_fields"] += sum(item["code"] == "missing" and item["severity"] == "review" for item in observation.issues)
        stats["invalid_fields"] += sum(item["code"] in ("invalid", "invalid_identity") and item["severity"] == "review" for item in observation.issues)
    return {
        "properties": len(properties), "observations": len(observations), "quarantined": sum(item.property_id is None for item in observations),
        "needs_review": states["needs_review"], "ready": sum(property.review_status in ("ready", "approved") and property.id not in awaiting_match for property in properties), "rejected": states["rejected"],
        "merged": sum(max(0, property.observation_count - 1) for property in properties),
        "imports": [{**batch_summary(batch),
                     "can_rollback": batch.id == latest_active,
                     "rolled_back_at": rollbacks[batch.id].created_at.isoformat() if batch.id in rollbacks else None}
                    for batch in batches],
        "source_stats": [{"source": source, **stats, "weights": SOURCE_WEIGHTS.get(source, {"physical": 1, "listing": 1, "estimate": 1})} for source, stats in sorted(source_stats.items())],
    }


def safe_csv_cell(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def export_csv(session, reviewed_only=False):
    properties = session.scalars(select(Property).where(Property.observation_count > 0, Property.review_status != "rejected").order_by(Property.id))
    awaiting_match = {property_id for match, _, _ in pending_matches(session) for property_id in (match.left_id, match.right_id)} if reviewed_only else set()
    output = io.StringIO(newline="")
    columns = ["property_id", *IDENTITY_FIELDS, *FIELDS, "review_status", "sources", "observation_count", "review_tags", "tags"]
    writer = csv.DictWriter(output, fieldnames=columns)
    writer.writeheader()
    for property in properties:
        if reviewed_only and (property.review_status == "needs_review" or property.id in awaiting_match):
            continue
        review_tags = [tag for tag in property.tags if tag["severity"] == "review"]
        row = {"property_id": property.id, **property.values, "review_status": property.review_status, "sources": "; ".join(property.sources), "observation_count": property.observation_count, "review_tags": json.dumps(review_tags, ensure_ascii=False), "tags": json.dumps(property.tags, ensure_ascii=False)}
        writer.writerow({key: safe_csv_cell(value) for key, value in row.items()})
    return output.getvalue()
