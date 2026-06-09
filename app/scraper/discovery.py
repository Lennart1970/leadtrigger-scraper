import os
import re
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

KEYWORDS = [
    "exhibitor", "exposant", "aussteller", "deelnemer", "sponsor",
    "directory", "floorplan", "participant", "brand", "company",
    "exposanten", "deelnemers", "ausstellerliste", "catalogue", "catalog",
]

HIGH_ANCHOR = [
    "exhibitor", "exposant", "deelnemer", "aussteller",
    "who is exhibiting", "floor plan", "brands", "directory",
    "participant", "sponsors", "exposantenlijst", "catalogue", "catalog",
]
HIGH_HREF = [
    "/exhibitors", "/directory", "/sponsors", "/floor-plan",
    "/brands", "/exposanten", "/deelnemers", "/aussteller",
    "/catalogue", "/catalog",
]

LOGIN_HINTS = [
    "authentication", "connection-box", "login", "sign-in", "signin",
    "authentification", "boite-de-connexion", "connexion",
]

SKIP_IFRAME = [
    "googletagmanager.com", "google.com", "doubleclick.net",
    "facebook.com", "youtube.com", "hotjar", "analytics",
]

PREFER_IFRAME = [
    "finderr", "edirectory", "mapyourshow", "cvent", "company-list",
    "exhibitor", "catalog", "standalone",
]

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; LeadtriggerScraper/1.0)"}


def _normalize_base(url: str) -> str:
    url = url.strip().rstrip("/")
    if not url.startswith("http"):
        url = "https://" + url
    return url


def _site_root(url: str) -> str:
    parsed = urlparse(_normalize_base(url))
    return f"{parsed.scheme}://{parsed.netloc}"


def _score_link(text: str, href: str) -> int:
    text = text.lower()
    href = href.lower()
    score = 0
    if any(hint in href for hint in LOGIN_HINTS):
        score -= 10
    if "exhibitor space" in text or "exhibitors space" in text:
        score -= 5
    score += sum(2 for kw in HIGH_ANCHOR if kw in text)
    score += sum(1 for kw in HIGH_HREF if kw in href)
    if "catalogue" in href or "/catalog" in href:
        score += 3
    return score


def _is_exhibitor_iframe(src: str) -> bool:
    lower = src.lower()
    if any(skip in lower for skip in SKIP_IFRAME):
        return False
    return any(pref in lower for pref in PREFER_IFRAME)


def find_via_sitemap(site_root: str) -> str:
    try:
        r = requests.get(f"{site_root}/sitemap.xml", timeout=10, headers=HEADERS)
        urls = re.findall(r"<loc>(.*?)</loc>", r.text)
        best = ""
        best_score = 0
        for found in urls:
            lower = found.lower()
            if not any(kw in lower for kw in KEYWORDS):
                continue
            score = _score_link("", lower)
            if score > best_score:
                best_score = score
                best = found
        return best if best_score >= 2 else ""
    except Exception:
        pass
    return ""


def find_via_homepage(site_root: str) -> str:
    try:
        r = requests.get(site_root, timeout=10, headers=HEADERS)
        soup = BeautifulSoup(r.text, "html.parser")
        best_score, best_url = 0, ""

        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith("#") or href.startswith("mailto:"):
                continue
            text = a.get_text(strip=True)
            score = _score_link(text, href)
            if score > best_score:
                best_score = score
                best_url = href if href.startswith("http") else urljoin(site_root + "/", href)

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
                "q": (
                    f'site:{domain} exhibitors OR catalogue OR "exhibitor list" '
                    f'OR "deelnemers" OR "exposanten"'
                ),
                "num": 5,
            },
            timeout=15,
        )
        for result in r.json().get("organic", []):
            link = result.get("link", "")
            if domain.replace("www.", "") in link.replace("www.", ""):
                return link
    except Exception:
        pass
    return ""


def find_via_iframe(page_url: str) -> str:
    try:
        r = requests.get(page_url, timeout=10, headers=HEADERS)
        soup = BeautifulSoup(r.text, "html.parser")
        candidates: list[tuple[int, str]] = []

        for iframe in soup.find_all("iframe"):
            src = iframe.get("src", "").strip()
            if not src.startswith("http"):
                continue
            lower = src.lower()
            if any(skip in lower for skip in SKIP_IFRAME):
                continue
            score = sum(3 for pref in PREFER_IFRAME if pref in lower)
            candidates.append((score, src))

        if not candidates:
            return ""
        return max(candidates, key=lambda item: item[0])[1]
    except Exception:
        pass
    return ""


def discover_exhibitor_url(input_url: str) -> tuple[str, list[str]]:
    """Return (best_url, steps_log)."""
    base = _normalize_base(input_url)
    site_root = _site_root(base)
    log: list[str] = []

    if any(kw in base.lower() for kw in KEYWORDS):
        log.append(f"Input URL looks like exhibitor page: {base}")
        iframe = find_via_iframe(base)
        if iframe and _is_exhibitor_iframe(iframe):
            log.append(f"Resolved iframe: {iframe}")
            return iframe, log
        return base, log

    for name, fn, arg in [
        ("sitemap", find_via_sitemap, site_root),
        ("homepage", find_via_homepage, site_root),
        ("serper", find_via_serper, urlparse(site_root).netloc.replace("www.", "")),
    ]:
        found = fn(arg)
        if found:
            log.append(f"Found via {name}: {found}")
            iframe = find_via_iframe(found)
            if iframe and _is_exhibitor_iframe(iframe):
                log.append(f"Resolved iframe: {iframe}")
                return iframe, log
            return found, log
        log.append(f"No match via {name}")

    return base, log
