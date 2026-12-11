import csv
import json
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[1]
LEDGER_FILE = BASE_DIR / "data" / "manual" / "business_decisions.csv"

ALLOWED_DECISIONS = {
    "KEEP",
    "MANUAL_REVIEW",
    "REJECT_AS_LEAD",
}

DECISION_FIELDS = [
    "decision_id",
    "osm_type",
    "osm_id",
    "decision",
    "decision_reason",
    "evidence_refs",
    "evidence_note",
    "reviewed_at_utc",
    "reviewer",
    "source_name",
    "source_category",
    "source_address",
    "source_website",
]

MANUAL_OUTPUT_FIELDS = [
    "manual_decision_id",
    "manual_decision",
    "manual_decision_reason",
    "manual_evidence_refs",
    "manual_evidence_note",
    "manual_reviewed_at_utc",
    "manual_reviewer",
    "manual_snapshot_status",
    "manual_decision_match_status",
    "agency_prospect_status",
]

SOURCE_SNAPSHOT_FIELDS = (
    "name",
    "category",
    "address",
    "website",
)

AGENCY_PROSPECT_STATUS = {
    "KEEP": "CONTINUE_QUALIFICATION",
    "MANUAL_REVIEW": "PENDING_MANUAL_REVIEW",
    "REJECT_AS_LEAD": "EXCLUDED",
}


def normalize_osm_identity(record):
    """Return a canonical OSM key, or None when either identity part is absent."""
    osm_type = str(record.get("osm_type") or "").strip().lower()
    osm_id = str(record.get("osm_id") or "").strip()

    if osm_type not in {"node", "way", "relation"}:
        return None
    if not osm_id or not osm_id.isdigit():
        return None

    return osm_type, osm_id


def _parse_evidence_refs(value, decision_id):
    try:
        evidence_refs = json.loads(value or "[]")
    except json.JSONDecodeError as error:
        raise ValueError(
            f"Invalid evidence_refs JSON for {decision_id}"
        ) from error

    if not isinstance(evidence_refs, list) or not all(
        isinstance(reference, str) and reference.strip()
        for reference in evidence_refs
    ):
        raise ValueError(
            f"evidence_refs must be a JSON array of non-empty strings for {decision_id}"
        )

    return evidence_refs


def load_manual_decisions(path=LEDGER_FILE):
    """Load a validated decision map keyed only by (osm_type, osm_id)."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Manual decision ledger not found: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        missing_fields = set(DECISION_FIELDS) - set(reader.fieldnames or [])
        if missing_fields:
            raise ValueError(
                "Manual decision ledger is missing columns: "
                + ", ".join(sorted(missing_fields))
            )

        decisions = {}
        decision_ids = set()

        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Manual decision ledger contains a malformed CSV row")

            decision_id = str(row.get("decision_id") or "").strip()
            if not decision_id:
                raise ValueError("Every manual decision requires decision_id")
            if decision_id in decision_ids:
                raise ValueError(f"Duplicate decision_id: {decision_id}")
            decision_ids.add(decision_id)

            key = normalize_osm_identity(row)
            if key is None:
                raise ValueError(
                    f"Manual decision {decision_id} has invalid OSM identity"
                )
            if key in decisions:
                raise ValueError(
                    f"Multiple manual decisions for OSM identity {key}"
                )

            decision = str(row.get("decision") or "").strip()
            if decision not in ALLOWED_DECISIONS:
                raise ValueError(
                    f"Unsupported decision {decision!r} for {decision_id}"
                )
            if not str(row.get("decision_reason") or "").strip():
                raise ValueError(f"Manual decision {decision_id} requires a reason")
            if not str(row.get("reviewed_at_utc") or "").strip():
                raise ValueError(f"Manual decision {decision_id} requires reviewed_at_utc")
            if not str(row.get("reviewer") or "").strip():
                raise ValueError(f"Manual decision {decision_id} requires reviewer")

            row["decision_id"] = decision_id
            row["osm_type"], row["osm_id"] = key
            row["decision"] = decision
            row["evidence_refs"] = _parse_evidence_refs(
                row.get("evidence_refs", ""),
                decision_id,
            )
            decisions[key] = row

    return decisions


def _snapshot_status(record, decision):
    comparable_fields = [
        field
        for field in SOURCE_SNAPSHOT_FIELDS
        if field in record
    ]

    if not comparable_fields:
        return "NOT_CHECKED"

    changed = any(
        str(record.get(field) or "") != str(decision.get(f"source_{field}") or "")
        for field in comparable_fields
    )
    if changed:
        return "SOURCE_CHANGED"

    if len(comparable_fields) < len(SOURCE_SNAPSHOT_FIELDS):
        return "PARTIAL"

    return "MATCH"


def apply_manual_decision(record, decisions):
    """Add manual disposition metadata without changing source or machine fields."""
    result = dict(record)
    result.update({field: "" for field in MANUAL_OUTPUT_FIELDS})

    key = normalize_osm_identity(record)
    if key is None:
        result["manual_snapshot_status"] = "NOT_CHECKED"
        result["manual_decision_match_status"] = "IDENTITY_MISSING"
        result["agency_prospect_status"] = "IDENTITY_MISSING_REVIEW"
        return result

    result["agency_prospect_status"] = "UNDECIDED"
    decision = decisions.get(key)
    if decision is None:
        result["manual_snapshot_status"] = "NOT_CHECKED"
        result["manual_decision_match_status"] = "NO_DECISION"
        return result

    result["manual_decision_id"] = decision["decision_id"]
    result["manual_decision"] = decision["decision"]
    result["manual_decision_reason"] = decision["decision_reason"]
    result["manual_evidence_refs"] = json.dumps(
        decision["evidence_refs"],
        ensure_ascii=False,
    )
    result["manual_evidence_note"] = decision["evidence_note"]
    result["manual_reviewed_at_utc"] = decision["reviewed_at_utc"]
    result["manual_reviewer"] = decision["reviewer"]
    snapshot_status = _snapshot_status(record, decision)
    result["manual_snapshot_status"] = snapshot_status
    if snapshot_status == "SOURCE_CHANGED":
        result["manual_decision_match_status"] = "SOURCE_CHANGED"
        result["agency_prospect_status"] = "SOURCE_CHANGED_REVIEW"
        return result
    if snapshot_status in {"PARTIAL", "NOT_CHECKED"}:
        result["manual_decision_match_status"] = "SOURCE_SNAPSHOT_INCOMPLETE"
        result["agency_prospect_status"] = "SOURCE_SNAPSHOT_REVIEW"
        return result

    result["manual_decision_match_status"] = "APPLIED"
    result["agency_prospect_status"] = AGENCY_PROSPECT_STATUS[decision["decision"]]

    return result