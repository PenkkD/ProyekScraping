
import csv
import urllib.request
import urllib.error
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin

BASE = Path(__file__).resolve().parents[1]
INPUT = BASE / "data/raw/austin_businesses.csv"
OUTPUT = BASE / "data/processed/website_audit.csv"


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""
        self.description = ""
        self.in_title = False
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)

        if tag == "title":
            self.in_title = True

        if tag == "meta" and attrs.get("name", "").lower() == "description":
            self.description = attrs.get("content", "")

        if tag == "a":
            href = attrs.get("href", "")
            if href:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def audit_website(url):
    result = {
        "status": "ERROR",
        "https": False,
        "title": "",
        "description": "",
        "contact_link": False,
        "error": "",
    }

    if not url:
        result["error"] = "Website tidak tercatat"
        return result

    try:
        request = urllib.request.Request(
            url,
            headers={"User-Agent": "LeadResearchPilot/1.0"},
        )

        with urllib.request.urlopen(request, timeout=20) as response:
            html = response.read(2_000_000).decode(
                "utf-8", errors="replace"
            )

            result["status"] = response.status
            result["https"] = response.url.startswith("https://")

        parser = PageParser()
        parser.feed(html)

        result["title"] = parser.title.strip()
        result["description"] = parser.description.strip()

        keywords = ("contact", "estimate", "quote", "appointment")
        result["contact_link"] = any(
            any(word in link.lower() for word in keywords)
            for link in parser.links
        )

    except Exception as error:
        result["error"] = str(error)

    return result


def main():
    with INPUT.open(encoding="utf-8-sig") as file:
        businesses = list(csv.DictReader(file))

    results = []

    for business in businesses:
        print("Memeriksa:", business["name"])

        audit = audit_website(business["website"])

        results.append({
            **business,
            **audit,
        })

        print("Status:", audit["status"])
        print("Judul:", audit["title"])

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    fields = list(results[0].keys()) if results else []

    with OUTPUT.open("w", newline="", encoding="utf-8-sig") as file:
        if fields:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            writer.writerows(results)

    print("\nAudit selesai:", OUTPUT)


if __name__ == "__main__":
    main()
