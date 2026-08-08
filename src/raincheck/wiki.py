import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
WIKIVOYAGE_API = "https://en.wikivoyage.org/w/api.php"

SOURCES = (("wikipedia", WIKIPEDIA_API), ("wikivoyage", WIKIVOYAGE_API))

# Wikimedia rejects requests without a descriptive User-Agent.
USER_AGENT = "raincheck/0.1 (databricks bootcamp capstone; github.com/anmolgaur45/raincheck)"


def _build_session() -> requests.Session:
    retry = Retry(
        total=5,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
    )
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


SESSION = _build_session()


def fetch_wikitext(api: str, title: str) -> tuple[str, str] | None:
    """Resolved title and raw wikitext, or None when the page does not exist."""
    resp = SESSION.get(
        api,
        params={
            "action": "parse",
            "page": title,
            "prop": "wikitext",
            "format": "json",
            "formatversion": "2",
            "redirects": "1",
        },
        timeout=60,
    )
    resp.raise_for_status()
    body = resp.json()
    if "error" in body:
        return None
    parsed = body["parse"]
    return parsed["title"], parsed["wikitext"]


def fetch_destination_pages(destination: dict) -> list[dict]:
    """Wikipedia and Wikivoyage wikitext for one destination.

    Wikivoyage names places plainly where Wikipedia disambiguates, so
    "Gokarna, Karnataka" and "Manali, Himachal Pradesh" are 404s there rather
    than redirects. Falling back to the plain name resolves both.
    """
    pages = []
    for source, api in SOURCES:
        found = fetch_wikitext(api, destination["wiki_title"])
        if found is None:
            found = fetch_wikitext(api, destination["name"])
        if found is None:
            continue
        title, wikitext = found
        pages.append(
            {
                "destination_slug": destination["slug"],
                "source": source,
                "page_title": title,
                "wikitext": wikitext,
            }
        )
    return pages
