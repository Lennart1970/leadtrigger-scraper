from .csv_output import to_apollo_csv
from .detect import detect_pattern
from .discovery import discover_exhibitor_url, find_via_iframe
from .extractors import (
    enrich_with_serper,
    extract_az_tabs,
    extract_finderr,
    extract_infinite_scroll,
    extract_nextjs,
    extract_static_html,
)


def scrape_event(
    input_url: str,
    *,
    pilot: bool = False,
    enrich: bool = True,
) -> dict:
    limit = 10 if pilot else None

    target_url, discovery_log = discover_exhibitor_url(input_url)
    pattern = detect_pattern(target_url)

    if pattern == "tier_3_iframe":
        iframe_url = find_via_iframe(target_url)
        if iframe_url:
            target_url = iframe_url
            pattern = detect_pattern(target_url)
            discovery_log.append(f"Pattern follow-up iframe: {iframe_url}")

    results: list[dict] = []
    note = ""

    if pattern == "tier_2_nextjs":
        results = extract_nextjs(target_url, limit)
    elif pattern == "tier_4_az_tabs":
        results = extract_az_tabs(target_url, limit)
    elif pattern == "tier_5_static_html":
        results = extract_static_html(target_url, limit)
    elif pattern == "tier_8_finderr":
        results = extract_finderr(target_url, limit)
    elif pattern == "tier_7_infinite_scroll":
        results = extract_infinite_scroll(target_url, limit)
    elif pattern in ("tier_1_algolia", "tier_6_cloudflare"):
        note = (
            "This page needs browser/API interception (Algolia or Cloudflare). "
            "Set SERPER_API_KEY and enable enrich for name-based fallback, "
            "or run the full tier locally with Playwright."
        )
        results = extract_static_html(target_url, limit)
        if not results:
            results = [{"name": line.strip(), "website": "", "domain": ""}
                       for line in _extract_names_from_page(target_url)[: (limit or 50)]]
    else:
        results = extract_static_html(target_url, limit)

    if enrich and results:
        missing = sum(1 for r in results if not r.get("domain"))
        if missing:
            results = enrich_with_serper(results, limit)

    with_domain = sum(1 for r in results if r.get("domain"))

    return {
        "input_url": input_url,
        "target_url": target_url,
        "pattern": pattern,
        "discovery_log": discovery_log,
        "note": note,
        "pilot": pilot,
        "count": len(results),
        "with_domain": with_domain,
        "results": results,
        "csv": to_apollo_csv(results),
    }


def _extract_names_from_page(url: str) -> list[str]:
    import requests
    from bs4 import BeautifulSoup

    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
        soup = BeautifulSoup(r.text, "html.parser")
        names = []
        for tag in soup.find_all(["h2", "h3", "h4", "strong"]):
            text = tag.get_text(strip=True)
            if 2 < len(text) < 80:
                names.append(text)
        return list(dict.fromkeys(names))
    except Exception:
        return []
