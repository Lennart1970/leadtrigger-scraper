import os
import re

import requests
from bs4 import BeautifulSoup

KEYWORDS = [
    "exhibitor", "exposant", "aussteller", "deelnemer", "sponsor",
    "directory", "floorplan", "participant", "brand", "company",
    "exposanten", "deelnemers", "ausstellerliste",
]

HIGH_ANCHOR = [
    "exhibitor", "exposant", "deelnemer", "aussteller",
    "who is exhibiting", "floor plan", "brands", "directory",
    "participant", "sponsors", "exposantenlijst",
]
HIGH_HREF = [
    "/exhibitors", "/directory", "/sponsors", "/floor-plan",
    "/brands", "/exposanten", "/deelnemers", "/aussteller",
]

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; LeadtriggerScraper/1.0)"}


def _normalize_base(url: str) -> str:
    url = url.strip().rstrip("/")
    if not url.startswith("http"):
        url = "https://" + url
    return url


def find_via_sitemap(base_url: str) -> str:
    try:
        r = requests.get(f"{base_url}/sitemap.xml", timeout=10, headers=HEADERS)
        urls = re.findall(r"<loc>(.*?)</loc>", r.text)
        for found in urls:
            if any(kw in found.lower() for kw in KEYWORDS):
                return found
    except Exception:
        pass
    return ""


def find_via_homepage(base_url: str) -> str:
    try:
        r = requests.get(base_url, timeout=10, headers=HEADERS)
        soup = BeautifulSoup(r.text, "html.parser")
        best_score, best_url = 0, ""

        for a in soup.find_all("a", href=True):
            score = 0
            text = a.get_text(strip=True).lower()
            href = a["href"].lower()
            score += sum(2 for kw in HIGH_ANCHOR if kw in text)
            score += sum(1 for kw in HIGH_HREF if kw in href)
            if score > best_score:
                best_score = score
                best_url = (
                    a["href"]
                    if a["href"].startswith("http")
                    else base_url + a["href"]
                )

        return best_url if best_score >= 2 else ""
    except Exception:
        return ""


def find_via_serper(domain: str) -> str:
    api_key = os.environ.get("SERPER_API_KEY")
    if not api_key:
        return ""
    try:
        r = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json={
                "q": f'site:{domain} exhibitors OR "exhibitor list" OR "deelnemers" OR "exposanten"',
                "num": 5,
            },
            timeout=15,
        )
        for result in r.json().get("organic", []):
            link = result.get("link", "")
            if domain in link:
                return link
    except Exception:
        pass
    return ""


def find_via_iframe(page_url: str) -> str:
    try:
        r = requests.get(page_url, timeout=10, headers=HEADERS)
        soup = BeautifulSoup(r.text, "html.parser")
        iframe = soup.find("iframe")
        if iframe and iframe.get("src"):
            src = iframe["src"]
            if src.startswith("http"):
                return src
    except Exception:
        pass
    return ""


def discover_exhibitor_url(input_url: str) -> tuple[str, list[str]]:
    """Return (best_url, steps_log)."""
    base = _normalize_base(input_url)
    log: list[str] = []

    if any(kw in base.lower() for kw in KEYWORDS):
        log.append(f"Input URL looks like exhibitor page: {base}")
        return base, log

    for name, fn, arg in [
        ("sitemap", find_via_sitemap, base),
        ("homepage", find_via_homepage, base),
        ("serper", find_via_serper, base.replace("https://", "").replace("http://", "").split("/")[0]),
    ]:
        found = fn(arg)
        if found:
            log.append(f"Found via {name}: {found}")
            iframe = find_via_iframe(found)
            if iframe:
                log.append(f"Resolved iframe: {iframe}")
                return iframe, log
            return found, log
        log.append(f"No match via {name}")

    return base, log
