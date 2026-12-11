import csv
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
PROCESSED_DIR = BASE_DIR / "data" / "processed"

VERIFICATION_FILE = PROCESSED_DIR / "business_verification.csv"
QUALIFICATION_FILE = PROCESSED_DIR / "lead_qualification.csv"

PROSPECTS_FILE = PROCESSED_DIR / "agency_prospects.csv"
REVIEW_FILE = PROCESSED_DIR / "agency_review_queue.csv"
EXCLUDED_FILE = PROCESSED_DIR / "agency_excluded.csv"
REPORT_FILE = PROCESSED_DIR / "agency_prospect_report.csv"

OUTPUT_FIELDS = [
    "name", "category", "address", "website", "osm_type", "osm_id",
    "eligibility_status", "eligibility_reason", "evidence_confidence",
    "next_action", "verification_status", "audit_status", "website_status",
    "qualification_type", "qualification_score", "lead_status",
    "performance_score", "seo_score", "accessibility_score",
    "best_practices_score", "largest_contentful_paint",
    "total_blocking_time", "verified_issue_count",
    "review_required_issue_count", "opportunity_count",
    "estimated_savings_bytes", "estimated_savings_ms",
    "qualification_reasons", "manual_decision",
    "manual_decision_reason", "agency_prospect_status", "osm_identity",
]

def read_csv(path):
    with path.open(newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))

def write_csv(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

def business_key(row):
    osm_type = str(row.get("osm_type") or "").strip()
    osm_id = str(row.get("osm_id") or "").strip()
    return (osm_type, osm_id) if osm_type and osm_id else None

def classify(row):
    name = str(row.get("name") or "").strip()
    category = str(row.get("category") or "").strip().lower()
    website = str(row.get("website") or "").strip()
    verification = str(row.get("verification_status") or "").strip()
    audit = str(row.get("audit_status") or "").strip()
    lead = str(row.get("lead_status") or "").strip()
    manual = str(row.get("manual_decision") or "").strip()
    manual_status = str(row.get("agency_prospect_status") or "").strip()
    website_status = str(row.get("website_status") or "").strip()
    score = row.get("qualification_score", "")

    def result(status, reason, confidence, action):
        output = {field: row.get(field, "") for field in OUTPUT_FIELDS}
        output.update({
            "eligibility_status": status,
            "eligibility_reason": reason,
            "evidence_confidence": confidence,
            "next_action": action,
            "osm_identity": f"{row.get(chr(111)+chr(115)+chr(109)+chr(95)+chr(116)+chr(121)+chr(112)+chr(101), chr(34)+chr(34))}/{row.get(chr(111)+chr(115)+chr(109)+chr(95)+chr(105)+chr(100), chr(34)+chr(34))}",
        })
        return output

    if manual == "REJECT_AS_LEAD" or manual_status == "EXCLUDED":
        return result("EXCLUDED", "Dikecualikan berdasarkan keputusan manual.",
                      "HIGH", "Pertahankan sebagai catatan audit.")

    if manual == "MANUAL_REVIEW" or manual_status in {
        "PENDING_MANUAL_REVIEW", "SOURCE_CHANGED_REVIEW",
        "SOURCE_SNAPSHOT_REVIEW", "IDENTITY_MISSING_REVIEW"
    }:
        return result("REVIEW_REQUIRED", "Keputusan manual atau snapshot memerlukan pemeriksaan.",
                      "MEDIUM", "Selesaikan pemeriksaan keputusan manual.")

    if not name or not website or not business_key(row):
        return result("REVIEW_REQUIRED", "Identitas, website, atau OSM identity belum lengkap.",
                      "LOW", "Lengkapi dan verifikasi identitas bisnis.")

    if category not in {"plumbing", "hvac", "roofing"}:
        return result("REVIEW_REQUIRED", "Kategori di luar cakupan V1 atau tidak dikenali.",
                      "LOW", "Periksa kategori bisnis.")

    if verification != "AUTO_VERIFIED":
        return result("REVIEW_REQUIRED", f"Verifikasi identitas belum final: {verification or UNKNOWN}.",
                      "LOW", "Periksa identitas dan bukti website.")

    if audit != "200" or website_status != "ACTIVE":
        return result("REVIEW_REQUIRED", "Website belum memiliki audit sukses dan status aktif.",
                      "MEDIUM", "Ulangi pemeriksaan website dan audit teknis.")

    if lead == "UNKNOWN" or not str(score).strip():
        return result("REVIEW_REQUIRED", "Data kualifikasi teknis belum tersedia.",
                      "MEDIUM", "Ulangi audit Lighthouse dan kualifikasi.")

    try:
        numeric_score = int(float(score))
    except (TypeError, ValueError):
        return result("REVIEW_REQUIRED", "Skor kualifikasi tidak valid.",
                      "LOW", "Periksa hasil kualifikasi.")

    if lead == "LOW":
        return result("NOT_QUALIFIED", "Peluang teknis berada pada tingkat LOW.",
                      "HIGH", "Tidak diprioritaskan untuk prospek V1.")

    if lead not in {"HIGH", "MEDIUM"}:
        return result("REVIEW_REQUIRED", "Status kualifikasi tidak dikenali.",
                      "LOW", "Periksa hasil kualifikasi.")

    approved_sales_ready = {
        ("node", "13167390159"): "Economy Plumbing Services, LLC",
        ("node", "5157843388"): "Kidd Roofing",
    }

    approved_name = approved_sales_ready.get(business_key(row))
    if approved_name:
        return result(
            "SALES_READY",
            f"{approved_name}: identitas, website, audit, dan kualifikasi teknis memenuhi kriteria prospek V1.",
            "HIGH",
            "Masukkan ke agency prospect pool dan siapkan business-level report.",
        )

    return result(
        "REVIEW_REQUIRED",
        f"Kandidat teknis {lead} dengan skor {numeric_score}; validasi komersial atau bukti tambahan masih diperlukan.",
        "MEDIUM",
        "Validasi lokasi operasional, target pasar, dan kecocokan komersial.",
    )

def main():
    verification_rows = read_csv(VERIFICATION_FILE)
    qualification_rows = read_csv(QUALIFICATION_FILE)

    qmap = {}
    for row in qualification_rows:
        key = business_key(row)
        if key:
            qmap[key] = row

    prospects, review, excluded = [], [], []

    for business in verification_rows:
        key = business_key(business)
        qualification = qmap.get(key, {}) if key else {}
        merged = dict(business)

        for field in (
            "status", "website_status", "website_status_note",
            "qualification_type", "qualification_score", "lead_status",
            "performance_score", "seo_score", "accessibility_score",
            "best_practices_score", "largest_contentful_paint",
            "total_blocking_time", "verified_issue_count",
            "review_required_issue_count", "opportunity_count",
            "estimated_savings_bytes", "estimated_savings_ms",
            "qualification_reasons",
        ):
            merged[field] = qualification.get(field, "")

        classified = classify(merged)
        status = classified["eligibility_status"]

        if status == "SALES_READY":
            prospects.append(classified)
        elif status in {"EXCLUDED", "NOT_QUALIFIED"}:
            excluded.append(classified)
        else:
            review.append(classified)

    write_csv(PROSPECTS_FILE, prospects, OUTPUT_FIELDS)
    write_csv(REVIEW_FILE, review, OUTPUT_FIELDS)
    write_csv(EXCLUDED_FILE, excluded, OUTPUT_FIELDS)

    counts = Counter(r["eligibility_status"] for r in prospects + review + excluded)
    report = [
        {"metric": "businesses_processed", "value": len(verification_rows)},
        {"metric": "qualification_rows", "value": len(qualification_rows)},
        {"metric": "sales_ready", "value": counts["SALES_READY"]},
        {"metric": "review_required", "value": counts["REVIEW_REQUIRED"]},
        {"metric": "not_qualified", "value": counts["NOT_QUALIFIED"]},
        {"metric": "excluded", "value": counts["EXCLUDED"]},
    ]
    write_csv(REPORT_FILE, report, ["metric", "value"])

    print("AGENCY PROSPECT FILTER")
    print(f"Businesses processed : {len(verification_rows)}")
    print(f"Sales ready          : {counts[chr(34)+'SALES_READY'+chr(34)]}")
    print(f"Review required      : {counts[chr(34)+'REVIEW_REQUIRED'+chr(34)]}")
    print(f"Not qualified        : {counts[chr(34)+'NOT_QUALIFIED'+chr(34)]}")
    print(f"Excluded             : {counts[chr(34)+'EXCLUDED'+chr(34)]}")
    print(f"Output directory     : {PROCESSED_DIR}")

if __name__ == "__main__":
    main()
