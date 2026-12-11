
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"
OUT = ROOT / "reports" / "agency_prospects"

TARGETS = {
    ("node", "13167390159"): "economy_plumbing_services.md",
    ("node", "5157843388"): "kidd_roofing.md",
}


def read_csv(filename):
    path = DATA / filename
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def index(rows):
    return {
        (r.get("osm_type", ""), r.get("osm_id", "")): r
        for r in rows
    }


def value(row, field):
    return row.get(field, "").strip() or "Not available"


def table(rows):
    lines = ["| Field | Value |", "|---|---|"]
    for label, val in rows:
        val = str(val).replace("|", "/").replace("\n", " ")
        lines.append(f"| {label} | {val} |")
    return "\n".join(lines)


def build_report(business, qualification, result, issues, opportunities):
    verified = [
        x for x in issues
        if x.get("review_required", "").lower() not in ("true", "1", "yes")
    ]
    review = [
        x for x in issues
        if x.get("review_required", "").lower() in ("true", "1", "yes")
    ]

    lines = [
        f"# Prospect Report: {value(business, 'name')}",
        "",
        "## Business Profile",
        table([
            ("Name", value(business, "name")),
            ("Category", value(business, "category")),
            ("Address", value(business, "address")),
            ("Website", value(business, "website")),
            ("OSM identity", f"{business.get('osm_type')}/{business.get('osm_id')}"),
            ("Eligibility", value(business, "eligibility_status")),
        ]),
        "",
        "## Business Verification",
        table([
            ("Verification", value(business, "verification_status")),
            ("HTTP status", value(business, "audit_status")),
            ("Identity match", value(business, "identity_match_score")),
            ("Title match", value(business, "title_match_score")),
            ("Description match", value(business, "description_match_score")),
            ("Domain match", value(business, "domain_match_score")),
            ("Category match", value(business, "category_match")),
            ("Evidence", value(business, "evidence_summary")),
            ("Page title", value(business, "page_title")),
            ("Page description", value(business, "page_description")),
        ]),
        "",
        "## Qualification",
        table([
            ("Status", value(qualification, "status")),
            ("Lead status", value(qualification, "lead_status")),
            ("Type", value(qualification, "qualification_type")),
            ("Score", value(qualification, "qualification_score")),
            ("Performance", value(qualification, "performance_score")),
            ("SEO", value(qualification, "seo_score")),
            ("Accessibility", value(qualification, "accessibility_score")),
            ("Best practices", value(qualification, "best_practices_score")),
            ("LCP ms", value(qualification, "largest_contentful_paint")),
            ("TBT ms", value(qualification, "total_blocking_time")),
            ("Verified issues", value(qualification, "verified_issue_count")),
            ("Review-required issues", value(qualification, "review_required_issue_count")),
            ("Opportunities", value(qualification, "opportunity_count")),
            ("Estimated savings bytes", value(qualification, "estimated_savings_bytes")),
            ("Qualification reasons", value(qualification, "qualification_reasons")),
        ]),
        "",
        "## Lighthouse Result",
        table([
            ("Audit status", value(result, "status")),
            ("Final URL", value(result, "final_url")),
            ("Performance", value(result, "performance_score")),
            ("SEO", value(result, "seo_score")),
            ("Accessibility", value(result, "accessibility_score")),
            ("Best practices", value(result, "best_practices_score")),
            ("FCP ms", value(result, "first_contentful_paint")),
            ("LCP ms", value(result, "largest_contentful_paint")),
            ("Speed index", value(result, "speed_index")),
            ("TBT ms", value(result, "total_blocking_time")),
            ("CLS", value(result, "cumulative_layout_shift")),
            ("Run ID", value(result, "run_id")),
            ("Fetch time", value(result, "fetch_time")),
        ]),
        "",
        "## Verified Findings",
    ]

    if verified:
        lines.append(table([
            (x.get("audit_id", ""), x.get("issue", ""))
            for x in verified
        ]))
    else:
        lines.append("No verified findings.")

    lines += ["", "## Findings Requiring Review"]
    if review:
        lines.append(table([
            (x.get("audit_id", ""), x.get("issue", ""))
            for x in review
        ]))
        lines.append(
            "These findings are not confirmed defects and require manual review."
        )
    else:
        lines.append("No review-required findings.")

    lines += ["", "## Lighthouse Opportunities"]
    if opportunities:
        lines.append(table([
            (x.get("audit_id", ""), x.get("issue", ""))
            for x in opportunities
        ]))
        savings = [
            int(x.get("estimated_savings_bytes") or 0)
            for x in opportunities
        ]
        lines.append(
            f"Largest individual estimated saving: {max(savings)} bytes."
        )
        lines.append(
            "Opportunity estimates may overlap; they are not added together "
            "and do not guarantee actual improvements."
        )
    else:
        lines.append("No recorded opportunities.")

    lines += [
        "",
        "## Potential Agency Discussion",
        "- Review verified technical findings with the business.",
        "- Confirm which performance or accessibility improvements are relevant.",
        "- Validate scope and expected outcomes before proposing remediation.",
        "",
        "## Evidence Limitations",
        "- Verification is a screening result, not a guarantee of current business activity.",
        "- Lighthouse results reflect the recorded audit environment.",
        "- Review-required findings are not confirmed defects.",
        "- Estimated savings are not guaranteed performance or revenue gains.",
        "",
    ]

    return "\n".join(lines)


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    businesses = index(read_csv("business_verification.csv"))
    qualifications = index(read_csv("lead_qualification.csv"))
    results = index(read_csv("lighthouse_results.csv"))
    prospects = index(read_csv("agency_prospects.csv"))
    all_issues = read_csv("lighthouse_issues.csv")
    all_opportunities = read_csv("lighthouse_opportunities.csv")

    report_index = []

    for identity, filename in TARGETS.items():
        business = businesses.get(identity)
        qualification = qualifications.get(identity)
        result = results.get(identity)
        prospect = prospects.get(identity)

        if not all((business, qualification, result, prospect)):
            raise ValueError(f"Missing source record: {identity}")

        if prospect.get("eligibility_status") != "SALES_READY":
            raise ValueError(f"Not SALES_READY: {identity}")

        issues = [
            x for x in all_issues
            if (x.get("osm_type"), x.get("osm_id")) == identity
        ]
        opportunities = [
            x for x in all_opportunities
            if (x.get("osm_type"), x.get("osm_id")) == identity
        ]

        report = build_report(
            business, qualification, result, issues, opportunities
        )
        (OUT / filename).write_text(report, encoding="utf-8")

        report_index.append({
            "name": business.get("name", ""),
            "osm_type": identity[0],
            "osm_id": identity[1],
            "report_file": filename,
            "eligibility_status": prospect.get("eligibility_status", ""),
        })

    with (OUT / "report_index.csv").open(
        "w", encoding="utf-8", newline=""
    ) as f:
        writer = csv.DictWriter(f, fieldnames=report_index[0].keys())
        writer.writeheader()
        writer.writerows(report_index)

    print("REPORTS GENERATED:", len(report_index))
    for row in report_index:
        print(row["name"], "->", row["report_file"])


if __name__ == "__main__":
    main()
