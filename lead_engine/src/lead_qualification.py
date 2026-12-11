
import csv
import re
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


# =========================================================
# PATHS
# =========================================================

BASE_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BASE_DIR / "data"
PROCESSED_DIR = DATA_DIR / "processed"

RESULTS_FILE = PROCESSED_DIR / "lighthouse_results.csv"
ISSUES_FILE = PROCESSED_DIR / "lighthouse_issues.csv"
OPPORTUNITIES_FILE = PROCESSED_DIR / "lighthouse_opportunities.csv"

OUTPUT_FILE = PROCESSED_DIR / "lead_qualification.csv"


# =========================================================
# MANUAL WEBSITE STATUS
# =========================================================

MANUAL_WEBSITE_STATUS = {
    "lantzhomeservices.com": {
        "status": "BOT_PROTECTED",
        "note": "Website menggunakan anti-bot verification; perlu pemeriksaan manual.",
    },
}


# =========================================================
# SCORING CONFIGURATION
# =========================================================

HIGH_THRESHOLD = 7
MEDIUM_THRESHOLD = 4

PERFORMANCE_THRESHOLDS = [
    (49, 3),
    (69, 2),
    (84, 1),
]

ISSUE_THRESHOLDS = [
    (5, 2),
    (2, 1),
]

SAVINGS_BYTES_THRESHOLDS = [
    (300_000, 2),
    (100_000, 1),
]


# =========================================================
# HELPERS
# =========================================================

def read_csv(path):
    if not path.exists():
        raise FileNotFoundError(f"File tidak ditemukan: {path}")

    with open(path, "r", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def save_csv(path, rows, fieldnames):
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=fieldnames,
            extrasaction="ignore",
        )
        writer.writeheader()
        writer.writerows(rows)


def parse_number(value):
    if value is None:
        return None

    match = re.search(
        r"-?\d+(?:\.\d+)?",
        str(value).replace(",", ""),
    )

    if not match:
        return None

    return float(match.group())


def parse_duration_ms(value):
    """
    Converts Lighthouse durations to milliseconds.

    Examples:
        2.5 s  -> 2500
        450 ms -> 450
    """
    if not value:
        return None

    value = str(value).strip()
    number = parse_number(value)

    if number is None:
        return None

    if "s" in value.lower() and "ms" not in value.lower():
        return number * 1000

    return number


def normalize_website(url):
    """
    Normalize URLs for matching.

    Removes:
    - www
    - trailing slash
    - query parameters
    - fragments
    """
    if not url:
        return ""

    try:
        parsed = urlsplit(url.strip().lower())

        hostname = (parsed.hostname or "").removeprefix("www.")
        path = parsed.path.rstrip("/")

        return hostname + path

    except Exception:
        return url.strip().lower().rstrip("/")


def is_true(value):
    return str(value).strip().lower() in {
        "true",
        "1",
        "yes",
    }


def get_latest_run_id(results):
    run_ids = [
        row.get("run_id", "")
        for row in results
        if row.get("run_id")
    ]

    if not run_ids:
        raise ValueError(
            "Tidak ditemukan run_id di lighthouse_results.csv"
        )

    return max(run_ids)


def add_threshold_points(value, thresholds):
    """
    Lower values receive more points.
    """
    if value is None:
        return 0

    for limit, points in thresholds:
        if value <= limit:
            return points

    return 0


def add_minimum_threshold_points(value, thresholds):
    """
    Higher values receive more points.
    """
    if value is None:
        return 0

    for minimum, points in thresholds:
        if value >= minimum:
            return points

    return 0


# =========================================================
# QUALIFICATION
# =========================================================

def qualify_lead(result, issues, opportunities):

    name = result.get("name", "")
    website = result.get("website", "")
    audit_status = result.get("status", "")

    # -----------------------------------------------------
    # Count issues and opportunities
    # -----------------------------------------------------

    issue_count = len(issues)

    review_required_count = sum(
        1
        for issue in issues
        if is_true(issue.get("review_required"))
    )

    verified_issue_count = (
        issue_count - review_required_count
    )

    opportunity_count = len(opportunities)

    byte_savings = [
        int(parse_number(row.get("estimated_savings_bytes")))
        for row in opportunities
        if parse_number(row.get("estimated_savings_bytes")) is not None
    ]

    time_savings = [
        parse_number(row.get("estimated_savings_ms"))
        for row in opportunities
        if parse_number(row.get("estimated_savings_ms")) is not None
    ]

    estimated_savings_bytes = max(byte_savings) if byte_savings else 0
    estimated_savings_ms = max(time_savings) if time_savings else 0

    # -----------------------------------------------------
    # Base output
    # -----------------------------------------------------

    base_output = {
        "run_id": result.get("run_id", ""),
        "name": name,
        "website": website,
        "category": result.get("category", ""),
        "address": result.get("address", ""),
        "osm_type": result.get("osm_type", ""),
        "osm_id": result.get("osm_id", ""),
        "status": audit_status,
        "website_status": "",
        "website_status_note": "",
        "qualification_type": "",
        "qualification_score": "",
        "lead_status": "UNKNOWN",
        "performance_score": result.get("performance_score", ""),
        "seo_score": result.get("seo_score", ""),
        "accessibility_score": result.get("accessibility_score", ""),
        "best_practices_score": result.get("best_practices_score", ""),
        "largest_contentful_paint": result.get(
            "largest_contentful_paint", ""
        ),
        "total_blocking_time": result.get("total_blocking_time", ""),
        "verified_issue_count": verified_issue_count,
        "review_required_issue_count": review_required_count,
        "opportunity_count": opportunity_count,
        "estimated_savings_bytes": estimated_savings_bytes,
        "estimated_savings_ms": round(estimated_savings_ms, 2),
        "qualification_reasons": "",
    }

    # -----------------------------------------------------
    # 1. Manual website status takes priority
    # -----------------------------------------------------

    website_key = normalize_website(website)
    manual_status = MANUAL_WEBSITE_STATUS.get(website_key)

    if manual_status:

        base_output["website_status"] = manual_status["status"]
        base_output["website_status_note"] = manual_status["note"]

        if manual_status["status"] == "DEAD":
            base_output["qualification_type"] = "RECOVERY_CANDIDATE"

        elif manual_status["status"] == "BOT_PROTECTED":
            base_output["qualification_type"] = "NEEDS_RECHECK"

        base_output["qualification_reasons"] = (
            "Status website berdasarkan verifikasi manual"
        )

        if manual_status["status"] in {"DEAD", "BOT_PROTECTED"}:
            base_output["estimated_savings_bytes"] = None
            base_output["estimated_savings_ms"] = None

        return base_output

    # -----------------------------------------------------
    # 2. Failed audit must not become a bad lead
    # -----------------------------------------------------

    if audit_status != "SUCCESS":

        base_output["website_status"] = "UNKNOWN"
        base_output["website_status_note"] = (
            "Status website belum dapat dipastikan karena audit gagal."
        )
        base_output["qualification_type"] = "NEEDS_RECHECK"
        base_output["qualification_reasons"] = (
            "Audit gagal atau website tidak dapat diperiksa"
        )

        return base_output

    # -----------------------------------------------------
    # 3. Parse Lighthouse metrics
    # -----------------------------------------------------

    performance = parse_number(
        result.get("performance_score")
    )

    seo = parse_number(
        result.get("seo_score")
    )

    accessibility = parse_number(
        result.get("accessibility_score")
    )

    best_practices = parse_number(
        result.get("best_practices_score")
    )

    lcp = parse_duration_ms(
        result.get("largest_contentful_paint")
    )

    tbt = parse_duration_ms(
        result.get("total_blocking_time")
    )

    base_output["website_status"] = "ACTIVE"
    base_output["website_status_note"] = (
        "Website berhasil diperiksa melalui Lighthouse."
    )

    # Missing Performance score: do not assign misleading score.
    if performance is None:

        base_output["qualification_type"] = "NEEDS_RECHECK"
        base_output["qualification_reasons"] = (
            "Data Performance tidak tersedia"
        )

        return base_output

    # -----------------------------------------------------
    # 4. Scoring
    # -----------------------------------------------------

    score = 0
    reasons = []

    # Performance
    points = add_threshold_points(
        performance,
        PERFORMANCE_THRESHOLDS,
    )

    if points:
        score += points
        reasons.append(
            f"Performance rendah (+{points})"
        )

    # Largest Contentful Paint
    if lcp is not None:

        points = 0

        if lcp > 4000:
            points = 2
        elif lcp > 2500:
            points = 1

        if points:
            score += points
            reasons.append(
                f"LCP tinggi (+{points})"
            )

    # Total Blocking Time
    if tbt is not None:

        points = 0

        if tbt > 2000:
            points = 2
        elif tbt > 600:
            points = 1

        if points:
            score += points
            reasons.append(
                f"TBT tinggi (+{points})"
            )

    # SEO
    if seo is not None and seo < 90:
        score += 1
        reasons.append(
            "SEO score di bawah 90 (+1)"
        )

    # Accessibility
    if accessibility is not None and accessibility < 90:
        score += 1
        reasons.append(
            "Accessibility score di bawah 90 (+1)"
        )

    # Best Practices
    if best_practices is not None and best_practices < 80:
        score += 1
        reasons.append(
            "Best Practices score di bawah 80 (+1)"
        )

    # Verified failed audits
    points = add_minimum_threshold_points(
        verified_issue_count,
        ISSUE_THRESHOLDS,
    )

    if points:
        score += points
        reasons.append(
            f"{verified_issue_count} verified failed audits (+{points})"
        )

    # Estimated byte savings
    points = add_minimum_threshold_points(
        estimated_savings_bytes,
        SAVINGS_BYTES_THRESHOLDS,
    )

    if points:
        score += points
        reasons.append(
            f"Potensi optimasi resource (+{points})"
        )

    # Estimated time savings
    if estimated_savings_ms >= 1000:
        score += 1
        reasons.append(
            "Potensi pengurangan waktu loading (+1)"
        )

    # -----------------------------------------------------
    # 5. Final lead status
    # -----------------------------------------------------

    if score >= HIGH_THRESHOLD:
        lead_status = "HIGH"

    elif score >= MEDIUM_THRESHOLD:
        lead_status = "MEDIUM"

    else:
        lead_status = "LOW"

    # -----------------------------------------------------
    # 6. Qualification type
    # -----------------------------------------------------

    qualification_types = []

    if (
        performance < 70
        or (lcp is not None and lcp > 2500)
        or (tbt is not None and tbt > 600)
        or estimated_savings_bytes >= 100_000
        or estimated_savings_ms >= 1000
    ):
        qualification_types.append("PERFORMANCE")

    if seo is not None and seo < 90:
        qualification_types.append("SEO")

    if accessibility is not None and accessibility < 90:
        qualification_types.append("ACCESSIBILITY")

    if best_practices is not None and best_practices < 80:
        qualification_types.append("BEST_PRACTICES")

    if verified_issue_count >= 2:
        qualification_types.append("TECHNICAL_ISSUES")

    if not qualification_types:
        qualification_types.append("NO_CLEAR_OPPORTUNITY")

    # -----------------------------------------------------
    # 7. Final output
    # -----------------------------------------------------

    base_output["qualification_score"] = score
    base_output["lead_status"] = lead_status
    base_output["qualification_type"] = "; ".join(
        qualification_types
    )
    base_output["qualification_reasons"] = "; ".join(reasons)

    return base_output


# =========================================================
# MAIN
# =========================================================

def main():

    print("=" * 55)
    print("LEAD QUALIFICATION ENGINE")
    print("=" * 55)

    results = read_csv(RESULTS_FILE)
    all_issues = read_csv(ISSUES_FILE)
    all_opportunities = read_csv(OPPORTUNITIES_FILE)
    manual_decisions = load_manual_decisions()

    latest_run_id = get_latest_run_id(results)

    print(f"Run ID: {latest_run_id}")

    # -----------------------------------------------------
    # Filter latest audit run
    # -----------------------------------------------------

    results = [
        row
        for row in results
        if row.get("run_id") == latest_run_id
    ]

    all_issues = [
        row
        for row in all_issues
        if row.get("run_id") == latest_run_id
    ]

    all_opportunities = [
        row
        for row in all_opportunities
        if row.get("run_id") == latest_run_id
    ]

    # -----------------------------------------------------
    # Group issues by website
    # -----------------------------------------------------

    issues_by_website = {}

    for row in all_issues:

        key = normalize_website(
            row.get("website")
        )

        issues_by_website.setdefault(key, []).append(row)

    # -----------------------------------------------------
    # Group opportunities by website
    # -----------------------------------------------------

    opportunities_by_website = {}

    for row in all_opportunities:

        key = normalize_website(
            row.get("website")
        )

        opportunities_by_website.setdefault(key, []).append(row)

    # -----------------------------------------------------
    # Qualify each business
    # -----------------------------------------------------

    qualified_leads = []

    for result in results:

        website_key = normalize_website(
            result.get("website")
        )

        issues = issues_by_website.get(
            website_key, []
        )

        opportunities = opportunities_by_website.get(
            website_key, []
        )

        lead = apply_manual_decision(
            qualify_lead(
                result,
                issues,
                opportunities,
            ),
            manual_decisions,
        )

        qualified_leads.append(lead)

    # -----------------------------------------------------
    # Sort leads by priority
    # -----------------------------------------------------

    priority = {
        "HIGH": 0,
        "MEDIUM": 1,
        "LOW": 2,
        "UNKNOWN": 3,
    }

    qualified_leads.sort(
        key=lambda row: (
            priority.get(row["lead_status"], 4),
            -(int(row["qualification_score"] or 0)),
            row["name"].lower(),
        )
    )

    # -----------------------------------------------------
    # CSV output columns
    # -----------------------------------------------------

    fieldnames = [
        "run_id",
        "name",
        "website",
        "category",
        "address",
        "osm_type",
        "osm_id",
        "status",
        "website_status",
        "website_status_note",
        "qualification_type",
        "qualification_score",
        "lead_status",
        "performance_score",
        "seo_score",
        "accessibility_score",
        "best_practices_score",
        "largest_contentful_paint",
        "total_blocking_time",
        "verified_issue_count",
        "review_required_issue_count",
        "opportunity_count",
        "estimated_savings_bytes",
        "estimated_savings_ms",
        "qualification_reasons",
    ] + MANUAL_OUTPUT_FIELDS

    save_csv(
        OUTPUT_FILE,
        qualified_leads,
        fieldnames,
    )

    # -----------------------------------------------------
    # Summary
    # -----------------------------------------------------

    summary = {
        "HIGH": 0,
        "MEDIUM": 0,
        "LOW": 0,
        "UNKNOWN": 0,
    }

    for lead in qualified_leads:
        summary[lead["lead_status"]] += 1

    print("\nQUALIFICATION SUMMARY")
    print("-" * 35)

    for status, count in summary.items():
        print(f"{status:10}: {count}")

    print("-" * 35)
    print(f"Total businesses: {len(qualified_leads)}")
    print(f"Output: {OUTPUT_FILE}")

    print("\nLead qualification selesai!")


if __name__ == "__main__":
    main()
