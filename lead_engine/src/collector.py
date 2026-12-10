
import csv
import json
import time
import urllib.parse
import urllib.request
import urllib
from pathlib import Path

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

OUTPUT = (
    Path(__file__).resolve().parents[1]
    / "data"
    / "raw"
    / "austin_businesses.csv"
)

# Austin, Texas: bounding box perkiraan
SOUTH, WEST, NORTH, EAST = 30.20, -97.85, 30.35, -97.65

CATEGORIES = {
    "plumbing": ['["craft"="plumber"]'],
    "hvac": ['["craft"="hvac"]'],
    "roofing": ['["craft"="roofer"]'],
}



def fetch_category(category, filters):
    selectors = []

    for tag in filters:
        selectors.append(
            f'node{tag}({SOUTH},{WEST},{NORTH},{EAST});'
        )
        selectors.append(
            f'way{tag}({SOUTH},{WEST},{NORTH},{EAST});'
        )

    query = f"""
    [out:json][timeout:60];
    (
        {"".join(selectors)}
    );
    out center tags;
    """

    data = urllib.parse.urlencode({"data": query}).encode()

    request = urllib.request.Request(
        OVERPASS_URL,
        data=data,
        headers={
            "User-Agent": "LeadResearchPilot/1.0"
        },
    )

    for attempt in range(3):
        try:
            print(f"Percobaan {attempt + 1}/3...")

            with urllib.request.urlopen(
                request, timeout=180
            ) as response:
                result = json.loads(response.read().decode())

            businesses = []

            for item in result.get("elements", []):
                tags = item.get("tags", {})

                name = tags.get("name", "").strip()

                # Abaikan objek OSM tanpa identitas bisnis
                if not name:
                    continue

                lat = item.get("lat")
                lon = item.get("lon")

                if "center" in item:
                    lat = item["center"]["lat"]
                    lon = item["center"]["lon"]

                address_parts = [
                    tags.get("addr:housenumber"),
                    tags.get("addr:street"),
                    tags.get("addr:city"),
                    tags.get("addr:state"),
                    tags.get("addr:postcode"),
                ]

                address = " ".join(
                    str(part) for part in address_parts if part
                )

                businesses.append({
                    "name": name,
                    "category": category,
                    "address": address,
                    "website": tags.get(
                        "website",
                        tags.get("contact:website", "")
                    ),
                    "latitude": lat,
                    "longitude": lon,
                    "osm_type": item.get("type", ""),
                    "osm_id": item.get("id", ""),
                })

            return businesses

        except (urllib.error.HTTPError,
                urllib.error.URLError,
                TimeoutError) as error:

            print(f"Request gagal: {error}")

            if attempt < 2:
                wait = 15 * (attempt + 1)
                print(f"Mencoba lagi dalam {wait} detik...")
                time.sleep(wait)
            else:
                raise

    return []



def main():
    all_businesses = []

    for category, filters in CATEGORIES.items():
        print(f"Mengambil kategori: {category}")

        try:
            results = fetch_category(category, filters)
            print(f"Ditemukan: {len(results)}")
            all_businesses.extend(results)
        except Exception as error:
            print(f"Gagal mengambil {category}: {error}")

        # Beri jeda agar tidak membebani layanan publik
        time.sleep(5)

    unique = {}

    for business in all_businesses:
        key = (business["osm_type"], business["osm_id"])
        unique[key] = business

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    fields = [
        "name", "category", "address", "website",
        "latitude", "longitude", "osm_type", "osm_id"
    ]

    with OUTPUT.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(unique.values())

    print(f"\nTotal unik: {len(unique)}")
    print(f"File tersimpan: {OUTPUT}")


if __name__ == "__main__":
    main()
