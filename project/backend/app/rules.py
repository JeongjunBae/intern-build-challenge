"""Deterministic normalization and field-level reconciliation of source observations."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
import json
import re


@dataclass(frozen=True)
class FieldRule:
    label: str
    kind: str
    group: str
    method: str = "weighted_mode"
    minimum: float | None = None
    maximum: float | None = None
    suspicious_minimum: float | None = None
    suspicious_maximum: float | None = None


FIELDS = {
    "zip": FieldRule("ZIP code", "zip", "physical"),
    "property_type": FieldRule("Property type", "property_type", "physical"),
    "beds": FieldRule("Bedrooms", "integer", "physical", minimum=0, maximum=30),
    "baths": FieldRule("Bathrooms", "decimal", "physical", minimum=0, maximum=30),
    "sqft": FieldRule("Floor area", "integer", "physical", "weighted_median", 1, 1_000_000, 300, 12_000),
    "year_built": FieldRule("Year built", "integer", "physical", minimum=1000, maximum=datetime.now().year + 2),
    "lot_sqft": FieldRule("Lot area", "integer", "physical", "weighted_median", 1, 100_000_000),
    "list_price": FieldRule("Listing price", "currency", "listing", "weighted_median", 1, 1_000_000_000, 10_000, 5_000_000),
    "arv_estimate": FieldRule("ARV estimate", "currency", "estimate", "weighted_median", 1, 1_000_000_000, 10_000, 10_000_000),
    "repair_estimate": FieldRule("Repair estimate", "currency", "estimate", "weighted_median", 0, 1_000_000_000),
    "rent_estimate_monthly": FieldRule("Monthly rent estimate", "currency", "estimate", "weighted_median", 0, 100_000_000, 100, 30_000),
    "days_listed": FieldRule("Days listed", "integer", "listing", "weighted_median", 0, 100_000),
    "status": FieldRule("Listing status", "status", "listing"),
    "listed_date": FieldRule("Listing date", "date", "listing"),
}
IDENTITY_FIELDS = ("address", "city", "state")
REVIEW_TAG_PRIORITY = {
    "invalid": 0,
    "invalid_identity": 0,
    "missing": 1,
    "suspicious": 2,
    "conflict": 3,
    "tie": 4,
    "ambiguous_date": 4,
}

SOURCE_WEIGHTS = {
    "County records": {"physical": 3, "listing": 1, "estimate": 1},
    "Partner feed": {"physical": 2, "listing": 3, "estimate": 2},
    "Agent spreadsheet": {"physical": 2, "listing": 3, "estimate": 3},
    "Legacy system": {"physical": 1, "listing": 1, "estimate": 1},
    "Manual entry": {"physical": 1, "listing": 1, "estimate": 1},
}
SOURCE_ALIASES = {
    "county records": "County records",
    "county record": "County records",
    "partner feed": "Partner feed",
    "partner feeds": "Partner feed",
    "agent spreadsheet": "Agent spreadsheet",
    "agent spreadsheets": "Agent spreadsheet",
    "agent listing": "Agent spreadsheet",
    "legacy": "Legacy system",
    "legacy system": "Legacy system",
    "manual entry": "Manual entry",
}
CITY_ALIASES = {"ft worth": "Fort Worth", "fort worth": "Fort Worth", "kansas cty": "Kansas City"}
SUFFIXES = {
    "street": "st", "avenue": "ave", "boulevard": "blvd", "road": "rd",
    "drive": "dr", "lane": "ln", "court": "ct", "place": "pl", "circle": "cir",
    "terrace": "ter", "parkway": "pkwy", "highway": "hwy", "trail": "trl",
    "way": "way", "square": "sq",
}
PROPERTY_TYPES = {"single family": "Single Family", "single family home": "Single Family", "duplex": "Duplex", "townhouse": "Townhouse", "townhome": "Townhouse"}
STATUSES = {"active": "Active", "new": "New", "pending": "Pending", "sold": "Sold", "closed": "Closed", "off market": "Off Market", "withdrawn": "Withdrawn"}
STATES = set("AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY AS GU MP PR VI".split())
MISSING = {"", "n/a", "na", "null", "none", "unknown", "-"}


def clean_text(value):
    return " ".join(str(value if value is not None else "").strip().split())


def source_name(value):
    cleaned = clean_text(value).replace("_", " ").lower()
    return SOURCE_ALIASES.get(cleaned, cleaned.title() if cleaned else "Unknown source")


def source_weight(source, field):
    return SOURCE_WEIGHTS.get(source, {}).get(FIELDS[field].group, 1)


def normalize_city(value):
    text = clean_text(value).lower().replace(".", "")
    return CITY_ALIASES.get(text, text.title())


def normalize_address(value):
    text = clean_text(value).lower().replace(".", "")
    text = re.sub(r"\s*#\s*", " unit ", text)
    text = re.sub(r"\b(?:apt|apartment|suite|ste|unit)\s+", "unit ", text)
    parts = clean_text(text.replace(",", " ")).split()
    unit_index = parts.index("unit") if "unit" in parts else len(parts)
    suffix_index = unit_index - 1
    if suffix_index >= 0:
        parts[suffix_index] = SUFFIXES.get(parts[suffix_index], parts[suffix_index])
    return " ".join(parts).title()


def property_identity(values):
    return json.dumps([str(values[field]).casefold() for field in IDENTITY_FIELDS], ensure_ascii=False)


def issue(field, code, message, before=None, after=None, severity="review"):
    if field == "listed_date":
        severity = "info"
    return {"field": field, "code": code, "message": message, "before": before, "after": after, "severity": severity}


def consolidate_review_tags(tags):
    """Keep one primary review issue per field with all of its explanations."""
    groups = defaultdict(list)
    for tag in tags:
        if tag["severity"] == "review":
            groups[tag["field"]].append(tag)

    primary = {}
    for field, field_tags in groups.items():
        ranked = sorted(field_tags, key=lambda tag: REVIEW_TAG_PRIORITY.get(tag["code"], 5))
        strongest = ranked[0]
        if len(ranked) > 1:
            messages = dict.fromkeys(tag["message"] for tag in ranked)
            strongest = {**strongest, "message": " ".join(messages)}
        primary[field] = strongest

    consolidated = []
    for tag in tags:
        if tag["severity"] != "review":
            consolidated.append(tag)
        elif tag["field"] in primary:
            consolidated.append(primary.pop(tag["field"]))
    return consolidated


def parse_field(field, raw):
    rule = FIELDS[field]
    label = rule.label
    text = clean_text(raw)
    if text.lower() in MISSING:
        return None, [issue(field, "missing", f"{label} was not supplied.", raw)]

    problems = []
    try:
        if rule.kind == "zip":
            if not re.fullmatch(r"\d{5}(?:-\d{4})?", text) or text[:5] == "00000":
                raise ValueError("expected five digits or ZIP+4")
            value = text[:5]
        elif rule.kind in ("property_type", "status"):
            options = PROPERTY_TYPES if rule.kind == "property_type" else STATUSES
            value = options[text.lower().replace("-", " ")]
        elif rule.kind == "date":
            if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", text):
                fmt = "%Y-%m-%d" if "-" in text else "%Y/%m/%d"
            elif re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", text):
                fmt = "%m/%d/%Y"
            elif re.fullmatch(r"\d{1,2}-\d{1,2}-\d{4}", text):
                fmt = "%d-%m-%Y"
            else:
                raise ValueError("unrecognized date format")
            value = datetime.strptime(text, fmt).date().isoformat()
            if fmt.startswith(("%m", "%d")):
                first, second = (int(part) for part in re.split(r"[-/]", text)[:2])
                if first <= 12 and second <= 12 and first != second:
                    convention = "month/day/year" if fmt.startswith("%m") else "day-month-year"
                    problems.append(issue(field, "ambiguous_date", f"Parsed using {convention}; both day and month are plausible.", raw, value))
        else:
            numeric = text
            if rule.kind == "currency":
                numeric = re.sub(r"^\$\s*", "", numeric)
            if field in ("sqft", "lot_sqft"):
                numeric = re.sub(r"\s*(?:sq\s*\.?\s*ft\.?|sqft|ft²)\s*$", "", numeric, flags=re.I)
            if "," in numeric and not re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?", numeric):
                raise ValueError("incorrect thousands separators")
            numeric = numeric.replace(",", "")
            if not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", numeric):
                raise ValueError("expected a number")
            number = Decimal(numeric)
            if rule.kind == "integer" and number != number.to_integral_value():
                raise ValueError("expected a whole number")
            if (rule.minimum is not None and number < rule.minimum) or (rule.maximum is not None and number > rule.maximum):
                raise ValueError("outside supported range")
            if rule.kind == "currency" and number != number.quantize(Decimal("0.01")):
                raise ValueError("expected at most two decimal places")
            value = int(number) if number == number.to_integral_value() else float(number)
            if (rule.suspicious_minimum is not None and number < rule.suspicious_minimum) or (rule.suspicious_maximum is not None and number > rule.suspicious_maximum):
                problems.append(issue(field, "suspicious", f"{label} is outside the screening range; verify the value.", raw, value))
    except (ValueError, KeyError, InvalidOperation, OverflowError):
        return None, [issue(field, "invalid", f"{label} has an unsupported format or value.", raw)]

    # Numeric storage changes type even when a CSV value is already formatted correctly.
    if str(value) != text or (raw is not None and str(raw) != text):
        if not (rule.kind in ("integer", "decimal", "currency") and re.fullmatch(r"\d+(?:\.\d+)?", text) and Decimal(text) == Decimal(str(value))):
            problems.append(issue(field, "normalized", f"Standardized {label}.", raw, value, "info"))
    return value, problems


def normalize_row(raw):
    values = {
        "address": normalize_address(raw.get("address")),
        "city": normalize_city(raw.get("city")),
        "state": clean_text(raw.get("state")).upper(),
    }
    problems = []
    for field in IDENTITY_FIELDS:
        value = values[field]
        if value.casefold() in MISSING or (field == "state" and value not in STATES):
            problems.append(issue(field, "invalid_identity", "A usable address, city and US state are required to identify the property.", raw.get(field)))
        elif value != raw.get(field):
            problems.append(issue(field, "normalized", f"Standardized {field}.", raw.get(field), value, "info"))
    for field in FIELDS:
        if field not in raw:
            values[field] = None
            continue
        value, field_issues = parse_field(field, raw.get(field))
        values[field] = value
        problems.extend(field_issues)
    source = source_name(raw.get("source"))
    if source != raw.get("source"):
        problems.append(issue("source", "normalized", "Standardized source label.", raw.get("source"), source, "info"))
    key = None if any(problem["code"] == "invalid_identity" for problem in problems) else property_identity(values)
    return {"key": key, "values": values, "source": source, "issues": problems}


def weighted_choice(votes, method, previous=None):
    """Return a reported value. On a tie, prefer the previous value, then a stable ordering."""
    totals = Counter()
    for value, weight in votes:
        if weight > 0:
            totals[value] += weight
    if not totals:
        return None, False
    ordered = sorted(totals)
    if method == "weighted_mode":
        highest = max(totals.values())
        choices = [value for value in ordered if totals[value] == highest]
    else:
        halfway = sum(totals.values()) / 2
        cumulative = 0
        choices = [ordered[-1]]
        for index, value in enumerate(ordered):
            cumulative += totals[value]
            if cumulative >= halfway:
                choices = [value]
                if cumulative == halfway and index + 1 < len(ordered):
                    choices.append(ordered[index + 1])
                break
    chosen = previous if previous in choices else choices[0]
    return chosen, len(choices) > 1


def reconcile_field(field, observations, previous=None, baseline_batch_ids=None):
    """Each source contributes a single vote. Its latest eligible batch supplies the vote."""
    rule = FIELDS[field]
    baseline_batch_ids = baseline_batch_ids or set()
    candidates = []
    for observation in observations:
        value = observation.values.get(field)
        provided = field in observation.raw
        issues = [item["code"] for item in observation.issues if item["field"] == field] if provided else []
        candidates.append({
            "observation_id": observation.id, "record_id": observation.raw.get("record_id") or observation.raw.get("id"),
            "source": observation.source, "batch_id": observation.batch_id,
            "raw_value": observation.raw.get(field), "value": value, "provided": provided,
            "issues": issues, "base_weight": source_weight(observation.source, field), "weight": 0,
        })

    valid = [candidate for candidate in candidates if candidate["value"] is not None]
    credible = [candidate for candidate in valid if "suspicious" not in candidate["issues"]]
    eligible = credible or valid
    by_source = defaultdict(list)
    for candidate in eligible:
        by_source[candidate["source"]].append(candidate)
    for source_candidates in by_source.values():
        # The initial catalog is historical evidence, including when backfilled after an upgrade.
        latest_batch = max(
            (candidate["batch_id"] for candidate in source_candidates),
            key=lambda batch_id: (batch_id not in baseline_batch_ids, batch_id),
        )
        recent = [candidate for candidate in source_candidates if candidate["batch_id"] == latest_batch]
        representative_value, _ = weighted_choice([(candidate["value"], 1) for candidate in recent], rule.method)
        representative = min((candidate for candidate in recent if candidate["value"] == representative_value), key=lambda candidate: candidate["observation_id"])
        representative["weight"] = representative["base_weight"]

    chosen, tie = weighted_choice([(candidate["value"], candidate["weight"]) for candidate in eligible], rule.method, previous)
    total_weight = sum(candidate["weight"] for candidate in eligible)
    supporting_weight = sum(candidate["weight"] for candidate in eligible if candidate["value"] == chosen)
    support = round(supporting_weight / total_weight, 3) if total_weight else None
    evidence = {"value": chosen, "method": rule.method, "support": support, "total_weight": total_weight, "candidates": candidates}
    # Listing dates describe source-specific listing events and may legitimately differ.
    if field == "listed_date":
        return chosen, [], evidence

    distinct = {candidate["value"] for candidate in valid}
    missing_count = sum(candidate["provided"] and candidate["value"] is None for candidate in candidates)
    tags = []
    if chosen is None:
        tags.append(issue(field, "missing", f"No usable {rule.label.lower()} was supplied by any source."))
    elif missing_count:
        tags.append(issue(field, "inferred", f"Filled {rule.label.lower()} from other observations; {missing_count} observation(s) had no usable value.", None, chosen, "info"))
    if len(distinct) > 1:
        tags.append(issue(field, "conflict", f"{len(distinct)} different values were reported for {rule.label.lower()}; selected {chosen} using {rule.method.replace('_', ' ')}.", sorted(distinct), chosen))
    if tie:
        tags.append(issue(field, "tie", "Source weights were tied. Review the selected value.", None, chosen))
    if any("suspicious" in candidate["issues"] for candidate in candidates):
        message = "Screening-range outliers were excluded from voting because plausible observations exist." if credible else "All usable observations fall outside the screening range."
        tags.append(issue(field, "suspicious", message, None, chosen))
    if missing_count and chosen is None and any("invalid" in candidate["issues"] for candidate in candidates):
        tags.append(issue(field, "invalid", "One or more reported values could not be parsed or validated."))
    return chosen, consolidate_review_tags(tags), evidence


def reconcile(observations, previous_values=None, baseline_batch_ids=None):
    previous_values = previous_values or {}
    values = {field: observations[0].values[field] for field in IDENTITY_FIELDS}
    tags, evidence = [], {}
    for field in FIELDS:
        value, field_tags, details = reconcile_field(field, observations, previous_values.get(field), baseline_batch_ids)
        values[field] = value
        tags.extend(field_tags)
        evidence[field] = details
    return values, tags, evidence
