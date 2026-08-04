"""Resolve destination coordinates once, then paste the output into destinations.py."""

import json
import sys

import requests

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"

# slug, display name, search term, admin1, region, wiki_title.
#
# The search term is not always the display name: the API knows Panaji as
# Panjim and Ooty as Udhagamandalam, and searching "Panaji" returns a village in
# Gujarat instead. admin1 disambiguates the several Delhis and Gokarnas.
SEEDS = [
    ("delhi", "Delhi", "Delhi", "National Capital Territory of Delhi", "north", "Delhi"),
    ("agra", "Agra", "Agra", "Uttar Pradesh", "north", "Agra"),
    ("rishikesh", "Rishikesh", "Rishikesh", "Uttarakhand", "north", "Rishikesh"),
    ("manali", "Manali", "Manali", "Himachal Pradesh", "north", "Manali, Himachal Pradesh"),
    ("amritsar", "Amritsar", "Amritsar", "Punjab", "north", "Amritsar"),
    ("madikeri", "Madikeri", "Madikeri", "Karnataka", "south", "Madikeri"),
    ("munnar", "Munnar", "Munnar", "Kerala", "south", "Munnar"),
    ("hampi", "Hampi", "Hampi", "Karnataka", "south", "Hampi"),
    ("gokarna", "Gokarna", "Gokarna", "Karnataka", "south", "Gokarna, Karnataka"),
    ("ooty", "Ooty", "Ooty", "Tamil Nadu", "south", "Ooty"),
    ("darjeeling", "Darjeeling", "Darjeeling", "West Bengal", "east", "Darjeeling"),
    ("gangtok", "Gangtok", "Gangtok", "Sikkim", "east", "Gangtok"),
    ("shillong", "Shillong", "Shillong", "Meghalaya", "east", "Shillong"),
    ("puri", "Puri", "Puri", "Odisha", "east", "Puri"),
    ("kolkata", "Kolkata", "Kolkata", "West Bengal", "east", "Kolkata"),
    ("panaji", "Panaji", "Panjim", "Goa", "west", "Panaji"),
    ("udaipur", "Udaipur", "Udaipur", "Rajasthan", "west", "Udaipur"),
    ("jaisalmer", "Jaisalmer", "Jaisalmer", "Rajasthan", "west", "Jaisalmer"),
    ("mumbai", "Mumbai", "Mumbai", "Maharashtra", "west", "Mumbai"),
    ("mahabaleshwar", "Mahabaleshwar", "Mahabaleshwar", "Maharashtra", "west", "Mahabaleshwar"),
]


def resolve(query: str, admin1: str) -> dict:
    resp = requests.get(
        GEOCODING_URL,
        params={"name": query, "count": 20, "language": "en", "format": "json"},
        timeout=30,
    )
    resp.raise_for_status()
    results = [r for r in resp.json().get("results", []) if r.get("country_code") == "IN"]
    if not results:
        raise LookupError(f"no indian result for {query}")
    for result in results:
        if result.get("admin1") == admin1:
            return result
    raise LookupError(f"{query} found in {[r.get('admin1') for r in results]}, wanted {admin1}")


def main() -> int:
    failures = 0
    print("DESTINATIONS = [")
    for slug, name, query, admin1, region, wiki_title in SEEDS:
        try:
            hit = resolve(query, admin1)
        except (LookupError, requests.RequestException) as exc:
            print(f"    # UNRESOLVED {slug}: {exc}")
            failures += 1
            continue
        row = {
            "slug": slug,
            "name": name,
            "state": hit["admin1"],
            "region": region,
            "latitude": round(hit["latitude"], 4),
            "longitude": round(hit["longitude"], 4),
            "elevation_m": int(hit["elevation"]) if hit.get("elevation") is not None else None,
            "wiki_title": wiki_title,
        }
        print(f"    {json.dumps(row)},")
    print("]")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
