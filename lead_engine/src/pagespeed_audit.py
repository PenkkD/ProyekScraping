
import csv
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


# ==========================================
# KONFIGURASI
# ==========================================

BASE_DIR = Path(__file__).resolve().parents[1]

INPUT_FILE = BASE_DIR / "data" / "processed" / "website_audit.csv"
OUTPUT_FILE = BASE_DIR / "data" / "processed" / "pagespeed_results.csv"

API_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"

# Opsional: isi environment variable PAGE_SPEED_API_KEY
API_KEY = os.getenv("PAGE_SPEED_API_KEY", "")

STRATEGY = "mobile"

CATEGORIES = [
    "PERFORMANCE",
    "SEO",
    "ACCESSIBILITY",
    "BEST_PRACTICES",
]

# Mode pengujian: hanya 1 bisnis dahulu
TEST_LIMIT = 1


# ==========================================
# MEMBACA DATA BISNIS
# ==========================================

def load_businesses():
    if not INPUT_FILE.exists():
        raise FileNotFoundError(
            f"File input tidak ditemukan: {INPUT_FILE}"
        )

    businesses = []

    with open(INPUT_FILE, "r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)

        if not reader.fieldnames:
            raise ValueError("CSV tidak memiliki header.")

        for row in reader:
            normalized = {
                str(key).strip().lower(): value
                for key, value in row.items()
                if key is not None
            }

            name = (
                normalized.get("name")
                or normalized.get("title")
                or "Unknown Business"
            )

            website = (
                normalized.get("website")
                or normalized.get("url")
                or ""
            ).strip()

            if not website:
                continue

            if not website.startswith(("http://", "https://")):
                website = "https://" + website

            businesses.append({
                "name": name,
                "website": website,
            })

    return businesses


# ==========================================
# REQUEST PAGESPEED API
# ==========================================

def run_pagespeed(website):
    params = [
        ("url", website),
        ("strategy", STRATEGY),
    ]

    for category in CATEGORIES:
        params.append(("category", category))

    if API_KEY:
        params.append(("key", API_KEY))

    query_string = urllib.parse.urlencode(params)

    request_url = f"{API_URL}?{query_string}"

    request = urllib.request.Request(
        request_url,
        headers={
            "User-Agent": "Mozilla/5.0 LeadResearchAudit/1.0"
        },
        method="GET",
    )

    with urllib.request.urlopen(request, timeout=120) as response:
        raw_data = response.read().decode("utf-8")

    return json.loads(raw_data)


# ==========================================
# MENGAMBIL HASIL AUDIT
# ==========================================

def extract_results(data):
    lighthouse = data.get("lighthouseResult", {})
    categories = lighthouse.get("categories", {})
    audits = lighthouse.get("audits", {})

    results = {}

    category_mapping = {
        "performance": "performance_score",
        "seo": "seo_score",
        "accessibility": "accessibility_score",
        "best-practices": "best_practices_score",
    }

    for api_name, output_name in category_mapping.items():
        category_data = categories.get(api_name, {})
        score = category_data.get("score")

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
        "interactive": "time_to_interactive",
    }

    for audit_id, output_name in metric_mapping.items():
        audit = audits.get(audit_id, {})
        results[output_name] = audit.get("displayValue", "")

    results["final_url"] = lighthouse.get("finalDisplayedUrl", "")
    results["fetch_time"] = lighthouse.get("fetchTime", "")

    return results


# ==========================================
# MENYIMPAN HASIL
# ==========================================

def save_results(results):
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = [
        "name",
        "website",
        "pagespeed_status",
        "pagespeed_error",
        "performance_score",
        "seo_score",
        "accessibility_score",
        "best_practices_score",
        "first_contentful_paint",
        "largest_contentful_paint",
        "speed_index",
        "total_blocking_time",
        "cumulative_layout_shift",
        "time_to_interactive",
        "final_url",
        "fetch_time",
    ]

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8",
        newline=""
    ) as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    print(f"\nHasil disimpan di: {OUTPUT_FILE}")


# ==========================================
# PROSES UTAMA
# ==========================================

def main():
    print("=" * 55)
    print("PAGESPEED AUDIT - DIAGNOSTIC MODE")
    print("=" * 55)

    businesses = load_businesses()

    print(f"Total bisnis dengan website: {len(businesses)}")

    if not businesses:
        print("Tidak ada website yang dapat diuji.")
        return

    # Batasi pengujian menjadi satu bisnis
    businesses = businesses[:TEST_LIMIT]

    results = []

    for index, business in enumerate(businesses, start=1):
        name = business["name"]
        website = business["website"]

        print(f"\n[{index}/{len(businesses)}] Menguji: {name}")
        print(f"Website: {website}")

        audit = {
            "name": name,
            "website": website,
            "pagespeed_status": "",
            "pagespeed_error": "",
        }

        try:
            data = run_pagespeed(website)

            extracted = extract_results(data)
            audit.update(extracted)

            audit["pagespeed_status"] = "SUCCESS"

            print("\nAudit berhasil.")
            print("Performance:", audit.get("performance_score"))
            print("SEO:", audit.get("seo_score"))
            print("Accessibility:", audit.get("accessibility_score"))

        except urllib.error.HTTPError as error:
            body = error.read().decode(
                "utf-8",
                errors="replace"
            )

            audit["pagespeed_status"] = f"HTTP_{error.code}"
            audit["pagespeed_error"] = body[:4000]

            print(f"\nHTTP Error: {error.code}")
            print("Detail respons Google:")
            print(body[:4000])

        except urllib.error.URLError as error:
            audit["pagespeed_status"] = "URL_ERROR"
            audit["pagespeed_error"] = str(error.reason)

            print("\nURL Error:", error.reason)

        except json.JSONDecodeError as error:
            audit["pagespeed_status"] = "JSON_ERROR"
            audit["pagespeed_error"] = str(error)

            print("\nGagal membaca JSON:", error)

        except Exception as error:
            audit["pagespeed_status"] = "ERROR"
            audit["pagespeed_error"] = str(error)

            print("\nError:", error)

        results.append(audit)

        # Jeda sebelum request berikutnya jika nanti limit dinaikkan
        if index < len(businesses):
            time.sleep(10)

    save_results(results)

    print("\nProses selesai.")


if __name__ == "__main__":
    main()
