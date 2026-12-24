"""Address screening, optional Jev ranking, and reviewer-confirmed aliases."""

from collections import defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import combinations
import os
import re

from sqlalchemy import select

from . import jev
from .models import Property, PropertyMatch, lock_writes, now
from .service import add_event, baseline_ids, confirmed_matches, pending_matches, property_observations, reconcile_property

SCAN_LIMIT = 24
MIN_STREET_SIMILARITY = 0.78
MATCH_FIELDS = ("address", "city", "state", "zip", "property_type", "beds", "baths", "sqft", "year_built", "list_price")


class MatchConflict(ValueError):
    pass


@dataclass(frozen=True)
class MatchPair:
    left_id: int
    right_id: int
    left_version: int
    right_version: int
    address_similarity: float
    left_fields: dict
    right_fields: dict

    @property
    def key(self):
        return f"pair_{self.left_id}_{self.right_id}"


def address_parts(values):
    address = values.get("address") or ""
    if len(address) > 200:
        return None
    street_address, _, unit = address.casefold().partition(" unit ")
    number, separator, street = street_address.partition(" ")
    if not separator or not street or not re.fullmatch(r"\d+[a-z]?(?:-\d+[a-z]?)?", number):
        return None
    return (values["state"], values["city"], number, unit), street


def shortlist(properties, existing, configured_model):
    blocks = defaultdict(list)
    for property in properties:
        parts = address_parts(property.values)
        if parts:
            block, street = parts
            blocks[block].append((property, street))

    pairs = []
    for members in blocks.values():
        for (left, left_street), (right, right_street) in combinations(members, 2):
            saved = existing.get((left.id, right.id))
            if saved and saved.status in ("dismissed", "merged"):
                continue
            if saved and saved.status == "pending" and (left.version, right.version) == (saved.left_version, saved.right_version):
                if configured_model is None or (saved.requested_model == configured_model and saved.probability is not None):
                    continue
            similarity = SequenceMatcher(None, left_street, right_street, autojunk=False).ratio()
            if similarity < MIN_STREET_SIMILARITY:
                continue
            left_fields = {field: left.values.get(field) for field in MATCH_FIELDS}
            right_fields = {field: right.values.get(field) for field in MATCH_FIELDS}
            pairs.append(MatchPair(left.id, right.id, left.version, right.version, similarity, left_fields, right_fields))
    return sorted(pairs, key=lambda pair: (-pair.address_similarity, pair.left_id, pair.right_id))[:SCAN_LIMIT]


def match_property(property):
    return {"id": property.id, "values": property.values, "overrides": property.overrides,
            "observation_count": property.observation_count, "version": property.version}


def list_matches(session):
    matches = [{"id": match.id, "status": match.status, "left": match_property(left), "right": match_property(right),
                "probability": match.probability, "model": match.model, "address_similarity": match.address_similarity}
               for match, left, right in pending_matches(session)]
    return sorted(matches, key=lambda match: (match["status"] != "reopened", match["probability"] is None,
                                              -(match["probability"] if match["probability"] is not None else match["address_similarity"]), match["id"]))


def scan_matches(session):
    api_key = os.environ.get("JEV_API_KEY", "").strip()
    configured_model = os.environ.get("JEV_MODEL", "").strip() or "jev-latest"
    existing = {(match.left_id, match.right_id): match for match in session.scalars(select(PropertyMatch))}
    matched = {property_id for match in confirmed_matches(session) for property_id in (match.left_id, match.right_id)}
    properties = session.scalars(select(Property).where(Property.observation_count > 0, Property.review_status != "rejected",
                                                      Property.id.not_in(matched)).order_by(Property.id))
    pairs = shortlist(properties, existing, configured_model if api_key else None)
    # Close the read transaction before calling Jev. Recheck the snapshot under the write lock before saving.
    session.rollback()
    if not pairs:
        return {"scanned": 0, "scored_by_jev": 0, "jev_available": bool(api_key)}
    state = {pair.key: {"left": pair.left_fields, "right": pair.right_fields} for pair in pairs}
    scores = jev.score_pairs(state, api_key=api_key, model=configured_model) if api_key else {}

    lock_writes(session)
    saved_count = jev_count = 0
    for pair in pairs:
        left, right = session.get(Property, pair.left_id), session.get(Property, pair.right_id)
        if (left.version, right.version) != (pair.left_version, pair.right_version):
            continue
        match = session.scalar(select(PropertyMatch).where(PropertyMatch.left_id == pair.left_id, PropertyMatch.right_id == pair.right_id))
        if match and match.status in ("dismissed", "merged"):
            continue
        probability, model = scores.get(pair.key, (None, None))
        if match is None:
            match = PropertyMatch(left_id=pair.left_id, right_id=pair.right_id, status="pending")
            session.add(match)
        elif probability is None and match.probability is not None and (match.left_version, match.right_version) == (pair.left_version, pair.right_version):
            continue
        match.left_version, match.right_version = pair.left_version, pair.right_version
        match.address_similarity = pair.address_similarity
        match.probability, match.model = probability, model
        match.requested_model = configured_model if model else None
        saved_count += 1
        jev_count += int(probability is not None)
    session.commit()
    return {"scanned": saved_count, "scored_by_jev": jev_count, "jev_available": bool(api_key)}


def review_match(session, match_id, *, action, left_version, right_version, keep_id, note):
    lock_writes(session)
    match = session.get(PropertyMatch, match_id)
    if match is None:
        return None
    left, right = session.get(Property, match.left_id), session.get(Property, match.right_id)
    versions = (left.version, right.version)
    if (match.status not in ("pending", "reopened") or versions != (left_version, right_version)
            or versions != (match.left_version, match.right_version) or min(left.observation_count, right.observation_count) == 0
            or "rejected" in (left.review_status, right.review_status)):
        raise MatchConflict("This suggestion changed. Scan again to review the current evidence.")

    if action == "dismiss":
        match.status = "dismissed"
        add_event(session, left, "duplicate_match_dismissed", note or "Reviewer kept the properties separate.",
                  actor="reviewer", after={"match_id": match.id, "other_property_id": right.id})
    else:
        if keep_id not in (left.id, right.id):
            raise MatchConflict("Choose which address to keep.")
        paired = {property_id for edge in confirmed_matches(session) for property_id in (edge.left_id, edge.right_id)}
        if paired.intersection((left.id, right.id)):
            raise MatchConflict("A property already belongs to a confirmed pair.")
        kept, absorbed = (left, right) if keep_id == left.id else (right, left)
        observations = property_observations(session, left.id) + property_observations(session, right.id)
        match.support_batches = sorted({row.batch_id for row in observations})
        match.kept_property_id = kept.id
        match.status = "merged"
        session.flush()
        kept.review_status = "ready"
        kept.review_note = None
        reconcile_property(session, kept, None, baseline_ids(session))
        absorbed.observation_count = 0
        absorbed.version += 1
        absorbed.updated_at = now()
        decision = {"match_id": match.id, "kept_property_id": kept.id, "kept_address": kept.values["address"],
                    "absorbed_property_id": absorbed.id, "absorbed_address": absorbed.values["address"],
                    "model": match.model, "probability": match.probability, "source_batch_ids": match.support_batches}
        for property in (kept, absorbed):
            add_event(session, property, "duplicate_match_confirmed", note or "Reviewer confirmed the two addresses refer to the same property.",
                      actor="reviewer", after=decision)
    session.commit()
    return {"id": match.id, "status": match.status, "kept_property_id": match.kept_property_id}
