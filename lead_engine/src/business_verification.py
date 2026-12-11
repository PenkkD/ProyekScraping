import csv
import re
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlsplit

try:
    from .manual_business_decisions import (
        MANUAL_OUTPUT_FIELDS,
        apply_manual_decision,
        load_manual_decisions,
    )
except ImportError:
    from manual_business_decisions import (
        MANUAL_OUTPUT_FIELDS,
        apply_manual_decision,
        load_manual_decisions,
    )


BASE_DIR = Path(__file__).resolve().parents[1]
BUSINESSES_FILE = BASE_DIR / "data" / "raw" / "austin_businesses.csv"
WEBSITE_AUDIT_FILE = BASE_DIR / "data" / "processed" / "website_audit.csv"
OUTPUT_FILE = BASE_DIR / "data" / "processed" / "business_verification.csv"
REVIEW_QUEUE_FILE = BASE_DIR / "data" / "processed" / "business_review_queue.csv"

AUTO_VERIFY_THRESHOLD = 0.65
DOMAIN_VERIFY_THRESHOLD = 0.78
OTHER_BUSINESS_THRESHOLD = 0.85
CURRENT_BUSINESS_CONFLICT_THRESHOLD = 0.35

STOP_WORDS = {
    "and",
    "co",
    "company",
    "inc",
    "llc",
    "of",
    "service",
    "services",
    "the",
}

SYNONYMS = {
    "conditioning": "air",
    "ac": "air",
    "heating": "heat",
    "plumbing": "plumber",
    "roofing": "roof",
    "roofers": "roof",
}

CATEGORY_TERMS = {
    "plumbing": {"plumber", "drain", "pipe"},
    "hvac": {"hvac", "heat", "heating", "cooling", "furnace", "duct", "ac"},
    "roofing": {"roof", "roofer"},
}

OUTPUT_FIELDS = [
    "name",
    "category",
    "address",
    "website",
    "osm_type",
    "osm_id",
    "verification_status",
    "decision_reason",
    "evidence_summary",
    "identity_match_score",
    "title_match_score",
    "description_match_score",
    "domain_match_score",
    "category_match",
    "audit_status",
    "page_title",
    "page_description",
] + MANUAL_OUTPUT_FIELDS


def read_csv(path):
    if not path.exists():
        raise FileNotFoundError(f"File tidak ditemukan: {path}")

    with path.open("r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def save_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def normalize_text(value):
    value = unicodedata.normalize("NFKD", str(value or ""))
    value = value.encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.findall(r"[a-z0-9]+", value))


def canonical_tokens(value):
    tokens = []

    for token in normalize_text(value).split():
        if token in STOP_WORDS:
            continue
        tokens.append(SYNONYMS.get(token, token))

    return tokens


def identity_match_score(name, evidence):
    name_tokens = canonical_tokens(name)
    evidence_tokens = canonical_tokens(evidence)

    if not name_tokens or not evidence_tokens:
        return 0.0

    token_coverage = len(set(name_tokens) & set(evidence_tokens)) / len(
        set(name_tokens)
    )
    compact_name = "".join(name_tokens)
    compact_evidence = "".join(evidence_tokens)
    compact_similarity = SequenceMatcher(
        None,
        compact_name,
        compact_evidence,
    ).ratio()

    if len(compact_name) >= 7 and compact_name in compact_evidence:
        compact_similarity = 1.0

    return max(token_coverage, compact_similarity)


def has_category_evidence(category, evidence):
    category = normalize_text(category)
    terms = CATEGORY_TERMS.get(category, set())
    evidence_tokens = set(canonical_tokens(evidence))
    normalized_evidence = normalize_text(evidence)

    if not terms:
        return False

    if terms & evidence_tokens:
        return True

    if category == "hvac":
        if re.search(
            r"\bac\b|\bair conditioning\b|\bindoor air quality\b",
            normalized_evidence,
        ):
            return True

        compact_evidence = normalized_evidence.replace(" ", "")
        return any(term in compact_evidence for term in ("heat", "hvac", "furnace", "cooling"))

    return False


def business_key(row):
    osm_type = str(row.get("osm_type", "")).strip()
    osm_id = str(row.get("osm_id", "")).strip()

    if osm_type and osm_id:
        return (osm_type, osm_id)

    return ("website", normalize_text(row.get("website", "")))


def make_decision(business, audit_rows, all_businesses):
    name = str(business.get("name", "")).strip()
    website = str(business.get("website", "")).strip()
    audit = audit_rows[0] if len(audit_rows) == 1 else {}
    audit_status = str(audit.get("status", "")).strip()
    page_title = str(audit.get("title", "")).strip()
    page_description = str(audit.get("description", "")).strip()
    try:
        domain = (urlsplit(website).hostname or "").removeprefix("www.").lower()
    except ValueError:
        domain = ""
    evidence = " ".join(part for part in (page_title, page_description, domain) if part)

    result = {
        **{field: business.get(field, "") for field in OUTPUT_FIELDS[:6]},
        "verification_status": "UNKNOWN",
        "decision_reason": "",
        "evidence_summary": "",
        "identity_match_score": "",
        "category_match": "",
        "audit_status": audit_status,
        "page_title": page_title,
        "page_description": page_description,
    }

    if not name or not website:
        missing = []
        if not name:
            missing.append("nama bisnis")
        if not website:
            missing.append("website")
        result["decision_reason"] = (
            "UNKNOWN: data " + " dan ".join(missing) + " tidak tersedia."
        )
        return result

    if len(audit_rows) > 1:
        result["verification_status"] = "NEEDS_REVIEW"
        result["decision_reason"] = (
            "Ditemukan beberapa baris audit untuk identitas OSM ini; perlu pemeriksaan manual."
        )
        return result

    if not audit_rows:
        result["verification_status"] = "NEEDS_REVIEW"
        result["decision_reason"] = (
            "Data audit website tidak ditemukan; kecocokan identitas belum dapat diuji."
        )
        return result

    try:
        http_status = int(audit_status)
    except ValueError:
        http_status = 0

    if not 200 <= http_status < 300:
        result["verification_status"] = "NEEDS_REVIEW"
        result["decision_reason"] = (
            "Website tidak memberikan respons HTTP sukses; identitas dan isi halaman perlu diperiksa manual."
        )
        result["evidence_summary"] = audit.get("error", "")
        return result

    title_score = identity_match_score(name, page_title)
    description_score = identity_match_score(name, page_description)
    domain_score = identity_match_score(name, domain)
    combined_score = max(title_score, description_score, domain_score)
    category_match = has_category_evidence(
        business.get("category", ""),
        evidence,
    )
    result["identity_match_score"] = round(combined_score, 3)
    result["title_match_score"] = round(title_score, 3)
    result["description_match_score"] = round(description_score, 3)
    result["domain_match_score"] = round(domain_score, 3)
    result["category_match"] = category_match

    evidence_parts = [
        f"kecocokan nama pada title {title_score:.2f}",
        f"kecocokan nama pada description {description_score:.2f}",
        f"kecocokan nama pada domain {domain_score:.2f}",
        "bukti kategori ditemukan" if category_match else "bukti kategori belum ditemukan",
    ]
    result["evidence_summary"] = "; ".join(evidence_parts)

    conflicting_businesses = []
    for other in all_businesses:
        if business_key(other) == business_key(business):
            continue

        other_name = str(other.get("name", "")).strip()
        other_tokens = canonical_tokens(other_name)
        if len(set(other_tokens)) < 2:
            continue

        other_score = identity_match_score(other_name, page_title)
        if other_score >= OTHER_BUSINESS_THRESHOLD:
            conflicting_businesses.append((other_name, other_score))

    strong_conflicts = [
        (other_name, score)
        for other_name, score in conflicting_businesses
        if score >= OTHER_BUSINESS_THRESHOLD
    ]

    if (
        strong_conflicts
        and title_score < CURRENT_BUSINESS_CONFLICT_THRESHOLD
        and not category_match
    ):
        conflicting_name, conflicting_score = max(
            strong_conflicts,
            key=lambda item: item[1],
        )
        result["verification_status"] = "REJECTED"
        result["decision_reason"] = (
            f"Title lebih cocok dengan bisnis lain ({conflicting_name}, {conflicting_score:.2f}) "
            "dan tidak memberi bukti kategori untuk bisnis ini."
        )
        return result

    if (
        http_status < 300
        and category_match
        and (
            title_score >= AUTO_VERIFY_THRESHOLD
            or description_score >= AUTO_VERIFY_THRESHOLD
            or domain_score >= DOMAIN_VERIFY_THRESHOLD
        )
    ):
        result["verification_status"] = "AUTO_VERIFIED"
        result["decision_reason"] = (
            "Kecocokan nama kuat pada title, description, atau domain; kategori bisnis juga didukung bukti."
        )
        return result

    result["verification_status"] = "NEEDS_REVIEW"
    result["decision_reason"] = (
        "Bukti identitas atau kategori belum cukup kuat untuk verifikasi otomatis."
    )
    return result


def requires_manual_action(row):
    if row.get("manual_decision_match_status") in {
        "IDENTITY_MISSING",
        "SOURCE_CHANGED",
        "SOURCE_SNAPSHOT_INCOMPLETE",
    }:
        return True

    manual_decision = row.get("manual_decision", "")
    if manual_decision == "MANUAL_REVIEW":
        return True
    if manual_decision in {"KEEP", "REJECT_AS_LEAD"}:
        return False

    return (
        row.get("verification_status") == "NEEDS_REVIEW"
    )


def main():
    businesses = read_csv(BUSINESSES_FILE)
    audits = read_csv(WEBSITE_AUDIT_FILE)
    manual_decisions = load_manual_decisions()

    audits_by_business = {}
    for audit in audits:
        audits_by_business.setdefault(business_key(audit), []).append(audit)

    verification_rows = [
        apply_manual_decision(
            make_decision(
                business,
                audits_by_business.get(business_key(business), []),
                businesses,
            ),
            manual_decisions,
        )
        for business in businesses
    ]
    review_rows = [
        row
        for row in verification_rows
        if requires_manual_action(row)
    ]

    save_csv(OUTPUT_FILE, verification_rows, OUTPUT_FIELDS)
    save_csv(REVIEW_QUEUE_FILE, review_rows, OUTPUT_FIELDS)

    counts = {}
    for row in verification_rows:
        status = row["verification_status"]
        counts[status] = counts.get(status, 0) + 1

    print("BUSINESS VERIFICATION SUMMARY")
    print("-" * 35)
    for status in ("AUTO_VERIFIED", "NEEDS_REVIEW", "REJECTED", "UNKNOWN"):
        print(f"{status:14}: {counts.get(status, 0)}")
    print(f"Total businesses: {len(verification_rows)}")
    print(f"Review queue: {len(review_rows)}")
    print(f"Output: {OUTPUT_FILE}")
    print(f"Queue: {REVIEW_QUEUE_FILE}")


if __name__ == "__main__":
    main()