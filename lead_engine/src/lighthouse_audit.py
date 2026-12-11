
import csv
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path


# ==========================================
# KONFIGURASI
# ==========================================

BASE_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BASE_DIR.parent

INPUT_FILE = BASE_DIR / "data" / "processed" / "website_audit.csv"
OUTPUT_DIR = BASE_DIR / "data" / "processed"

# Semua output menggunakan REPLACE setiap run
RESULTS_FILE = OUTPUT_DIR / "lighthouse_results.csv"
ISSUES_FILE = OUTPUT_DIR / "lighthouse_issues.csv"
OPPORTUNITIES_FILE = OUTPUT_DIR / "lighthouse_opportunities.csv"

CHROME_PATH = (
    Path.home()
    / ".cache/ms-playwright/chromium-1254/chrome-linux64/chrome"
)

TEST_LIMIT = 15
TIMEOUT = 240


# Audit diagnostik yang perlu diperiksa manual.
# Gagal pada audit ini belum tentu berarti masalah
# langsung yang berdampak pada pengunjung.
REVIEW_REQUIRED_AUDITS = {
    "inspector-issues",
    "errors-in-console",
    "third-party-cookies",
    "valid-source-maps",
}


# ==========================================
# HEADER CSV
# ==========================================

RESULT_FIELDS = [
    "run_id",
    "name",
    "website",
    "category",
    "address",
    "osm_type",
    "osm_id",
    "status",
    "error",
    "performance_score",
    "seo_score",
    "accessibility_score",
    "best_practices_score",
    "first_contentful_paint",
    "largest_contentful_paint",
    "speed_index",
    "total_blocking_time",
    "cumulative_layout_shift",
    "final_url",
    "fetch_time",
]

ISSUE_FIELDS = [
    "run_id",
    "name",
    "website",
    "category",
    "address",
    "osm_type",
    "osm_id",
    "audit_category",
    "audit_id",
    "issue",
    "score",
    "display_value",
    "description",
    "review_required",
]

OPPORTUNITY_FIELDS = [
    "run_id",
    "name",
    "website",
    "osm_type",
    "osm_id",
    "category",
    "audit_category",
    "audit_id",
    "issue",
    "score",
    "display_value",
    "description",
    "estimated_savings_ms",
    "estimated_savings_bytes",
]


# ==========================================
# MEMBACA DATA BISNIS
# ==========================================

def load_businesses():
    businesses = []

    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"File input tidak ditemukan: {INPUT_FILE}"
        )

    with open(
        INPUT_FILE,
        "r",
        encoding="utf-8-sig",
        newline=""
    ) as file:

        reader = csv.DictReader(file)

        for row in reader:
            website = (row.get("website") or "").strip()

            if not website:
                continue

            if not website.startswith(("http://", "https://")):
                website = "https://" + website

            businesses.append({
                "name": row.get("name") or "Unknown Business",
                "website": website,
                "category": row.get("category", ""),
                "address": row.get("address", ""),
                "osm_type": row.get("osm_type", ""),
                "osm_id": row.get("osm_id", ""),
            })

    return businesses


# ==========================================
# MENJALANKAN LIGHTHOUSE
# ==========================================

def run_lighthouse(website):
    command = [
        "npx",
        "--no-install",
        "lighthouse",
        website,
        "--chrome-path",
        str(CHROME_PATH),
        "--chrome-flags=--headless --no-sandbox --disable-dev-shm-usage",
        "--output=json",
        "--quiet",
        "--only-categories=performance,seo,accessibility,best-practices",
    ]

    result = subprocess.run(
        command,
        cwd=PROJECT_DIR,
        capture_output=True,
        text=True,
        timeout=TIMEOUT,
    )

    if result.returncode != 0:
        error_message = result.stderr or result.stdout
        raise RuntimeError(error_message[-4000:])

    return json.loads(result.stdout)


# ==========================================
# HELPER
# ==========================================

def get_category_mapping(report):
    categories = report.get("categories", {})
    audit_categories = {}

    for category_id, category_data in categories.items():
        category_name = category_data.get("title", category_id)

        for audit_ref in category_data.get("auditRefs", []):
            audit_id = audit_ref.get("id")

            if audit_id:
                audit_categories.setdefault(
                    audit_id, set()
                ).add(category_name)

    return audit_categories


def get_category_name(audit_id, audit_categories):
    return "; ".join(
        sorted(audit_categories.get(audit_id, set()))
    )


def positive_number(value):
    if isinstance(value, (int, float)) and value > 0:
        return value

    return ""


# ==========================================
# EKSTRAK SKOR DAN METRIK
# ==========================================

def extract_results(report):
    categories = report.get("categories", {})
    audits = report.get("audits", {})

    results = {}

    category_mapping = {
        "performance": "performance_score",
        "seo": "seo_score",
        "accessibility": "accessibility_score",
        "best-practices": "best_practices_score",
    }

    for category, output_name in category_mapping.items():
        score = categories.get(category, {}).get("score")

        results[output_name] = (
            round(score * 100, 1)
            if isinstance(score, (int, float))
            else ""
        )

    metric_mapping = {
        "first-contentful-paint": "first_contentful_paint",
        "largest-contentful-paint": "largest_contentful_paint",
        "speed-index": "speed_index",
        "total-blocking-time": "total_blocking_time",
        "cumulative-layout-shift": "cumulative_layout_shift",
    }

    for audit_id, output_name in metric_mapping.items():
        results[output_name] = (
            audits.get(audit_id, {}).get("displayValue", "")
        )

    results["final_url"] = report.get("finalDisplayedUrl", "")
    results["fetch_time"] = report.get("fetchTime", "")

    return results


# ==========================================
# EKSTRAK VERIFIED ISSUES
# ==========================================

def extract_issues(report, business, run_id):
    audits = report.get("audits", {})
    audit_categories = get_category_mapping(report)

    issues = []

    for audit_id, audit in audits.items():
        score = audit.get("score")
        display_mode = audit.get("scoreDisplayMode", "")

        # Hanya audit binary yang benar-benar gagal.
        if display_mode != "binary":
            continue

        if score != 0:
            continue

        issues.append({
            "run_id": run_id,
            "name": business["name"],
            "website": business["website"],
            "category": business.get("category", ""),
            "address": business.get("address", ""),
            "osm_type": business.get("osm_type", ""),
            "osm_id": business.get("osm_id", ""),
            "audit_category": get_category_name(
                audit_id, audit_categories
            ),
            "audit_id": audit_id,
            "issue": audit.get("title", ""),
            "score": score,
            "display_value": audit.get("displayValue", ""),
            "description": audit.get("description", ""),
            "review_required": (
                audit_id in REVIEW_REQUIRED_AUDITS
            ),
        })

    return issues


# ==========================================
# EKSTRAK OPTIMIZATION OPPORTUNITIES
# ==========================================

def extract_opportunities(report, business, run_id):
    audits = report.get("audits", {})
    audit_categories = get_category_mapping(report)

    opportunities = []

    for audit_id, audit in audits.items():
        score = audit.get("score")
        display_mode = audit.get("scoreDisplayMode", "")

        # Hanya audit yang menyediakan estimasi penghematan.
        if display_mode != "metricSavings":
            continue

        if not isinstance(score, (int, float)):
            continue

        if score >= 1:
            continue

        details = audit.get("details") or {}

        savings_ms = positive_number(
            details.get("overallSavingsMs")
        )

        savings_bytes = positive_number(
            details.get("overallSavingsBytes")
        )

        # Jangan masukkan temuan tanpa penghematan nyata.
        if savings_ms == "" and savings_bytes == "":
            continue

        opportunities.append({
            "run_id": run_id,
            "name": business["name"],
            "website": business["website"],
            "osm_type": business.get("osm_type", ""),
            "osm_id": business.get("osm_id", ""),
            "category": business.get("category", ""),
            "audit_category": get_category_name(
                audit_id, audit_categories
            ),
            "audit_id": audit_id,
            "issue": audit.get("title", ""),
            "score": round(score * 100, 1),
            "display_value": audit.get("displayValue", ""),
            "description": audit.get("description", ""),
            "estimated_savings_ms": savings_ms,
            "estimated_savings_bytes": savings_bytes,
        })

    return opportunities


# ==========================================
# MENYIMPAN CSV (REPLACE)
# ==========================================

def save_csv(file_path, fields, rows):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with open(
        file_path,
        "w",
        encoding="utf-8",
        newline=""
    ) as file:

        writer = csv.DictWriter(
            file,
            fieldnames=fields,
            extrasaction="ignore"
        )

        writer.writeheader()
        writer.writerows(rows)

    print(f"Tersimpan: {file_path.name} ({len(rows)} baris)")


# ==========================================
# MAIN
# ==========================================

def main():
    print("=" * 60)
    print("LOCAL LIGHTHOUSE AUDIT + OPPORTUNITY DETECTOR")
    print("=" * 60)

    if not CHROME_PATH.exists():
        raise FileNotFoundError(
            f"Chromium tidak ditemukan: {CHROME_PATH}"
        )

    businesses = load_businesses()

    print(f"Total bisnis dengan website: {len(businesses)}")

    if not businesses:
        print("Tidak ada website untuk diuji.")
        return

    businesses = businesses[:TEST_LIMIT]

    run_id = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ"
    )

    results = []
    all_issues = []
    all_opportunities = []

    for index, business in enumerate(businesses, start=1):
        print(
            f"\n[{index}/{len(businesses)}] "
            f"{business['name']}"
        )
        print(business["website"])

        row = {
            "run_id": run_id,
            "name": business["name"],
            "website": business["website"],
            "category": business.get("category", ""),
            "address": business.get("address", ""),
            "osm_type": business.get("osm_type", ""),
            "osm_id": business.get("osm_id", ""),
            "status": "",
            "error": "",
        }

        try:
            report = run_lighthouse(business["website"])

            row.update(extract_results(report))
            row["status"] = "SUCCESS"

            issues = extract_issues(
                report,
                business,
                run_id
            )

            opportunities = extract_opportunities(
                report,
                business,
                run_id
            )

            all_issues.extend(issues)
            all_opportunities.extend(opportunities)

            print("Status: SUCCESS")
            print("Performance:", row["performance_score"])
            print("SEO:", row["seo_score"])
            print("Accessibility:", row["accessibility_score"])
            print("Best Practices:", row["best_practices_score"])
            print("Failed checks:", len(issues))
            print("Optimization opportunities:", len(opportunities))

        except Exception as error:
            row["status"] = "ERROR"
            row["error"] = str(error)

            print("Status: ERROR")
            print("Detail:", str(error)[:1000])

        results.append(row)

    # Semua file di-replace setiap run.
    save_csv(
        RESULTS_FILE,
        RESULT_FIELDS,
        results
    )

    save_csv(
        ISSUES_FILE,
        ISSUE_FIELDS,
        all_issues
    )

    save_csv(
        OPPORTUNITIES_FILE,
        OPPORTUNITY_FIELDS,
        all_opportunities
    )

    successful = sum(
        1 for row in results
        if row["status"] == "SUCCESS"
    )

    failed = len(results) - successful

    review_count = sum(
        1 for issue in all_issues
        if issue["review_required"]
    )

    print("\n" + "=" * 60)
    print("AUDIT SELESAI")
    print("Bisnis diproses:", len(results))
    print("Audit berhasil:", successful)
    print("Audit gagal:", failed)
    print("Total failed checks:", len(all_issues))
    print("Perlu review manual:", review_count)
    print("Optimization opportunities:", len(all_opportunities))
    print("=" * 60)


if __name__ == "__main__":
    main()
