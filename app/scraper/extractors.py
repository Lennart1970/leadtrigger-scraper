import json
import math
import os
import re
import string
import time
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; LeadtriggerScraper/1.0)"}

EXCLUDED_DOMAINS = {
    "linkedin.com", "twitter.com", "x.com", "facebook.com", "instagram.com",
    "youtube.com", "wikipedia.org", "bloomberg.com", "crunchbase.com",
    "mapyourshow.com", "hsforms.com", "hubspot.com", "cloudflare.com",
}

SERPER_EXCLUDED = [
    "linkedin", "facebook", "twitter", "instagram", "youtube",
    "wikipedia", "bloomberg", "crunchbase", "glassdoor", "indeed",
]


def clean_domain(url: str) -> str:
    if not url:
        return ""
    url = re.sub(r"^https?://", "", url.lower().strip())
    url = re.sub(r"^www\.", "", url)
    return url.split("/")[0].split("?")[0]


def _cap(results: list[dict], limit: int | None) -> list[dict]:
    return results[:limit] if limit else results


def extract_static_html(url: str, limit: int | None = None) -> list[dict]:
    r = requests.get(url, headers=HEADERS, timeout=15)
    soup = BeautifulSoup(r.text, "html.parser")
    event_domain = urlparse(url).netloc.replace("www.", "")

    results = []
    seen = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        name = a.get_text(strip=True)
        if not href.startswith("http"):
            continue
        link_domain = urlparse(href).netloc.replace("www.", "")
        if link_domain == event_domain:
            continue
        if any(ex in link_domain for ex in EXCLUDED_DOMAINS):
            continue
        if len(name) < 2 or name in seen:
            continue
        seen.add(name)
        results.append({"name": name, "website": href, "domain": link_domain})

    return _cap(results, limit)


def extract_nextjs(url: str, limit: int | None = None) -> list[dict]:
    html = requests.get(url, headers=HEADERS, timeout=15).text
    match = re.search(
        r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL
    )
    if not match:
        return []

    data = json.loads(match.group(1))
    props = data.get("props", {}).get("pageProps", {})
    exhibitors = (
        props.get("exhibitors")
        or props.get("companies")
        or props.get("initialData", {}).get("exhibitors")
        or props.get("data", {}).get("exhibitors")
        or []
    )

    results = []
    for ex in exhibitors:
        name = ex.get("name") or ex.get("companyName", "")
        website = ex.get("website") or ex.get("url") or ex.get("websiteUrl", "")
        if name:
            results.append({
                "name": name,
                "website": website,
                "domain": clean_domain(website),
            })

    return _cap(results, limit)


def extract_az_tabs(url: str, limit: int | None = None) -> list[dict]:
    parsed = urlparse(url)
    base = f"{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip('/')}"
    query = parsed.query

    if "qchar=" in query:
        letter_param = "?" + re.sub(r"qchar=[^&]*", "qchar={letter}", query)
        if "qchar={letter}" not in letter_param:
            letter_param += "&qchar={letter}" if "?" in letter_param else "?qchar={letter}"
    elif "letter=" in query:
        letter_param = "?" + re.sub(r"letter=[^&]*", "letter={letter}", query)
    else:
        letter_param = "?qchar={letter}"

    all_exhibitors: list[dict] = []
    seen_names: set[str] = set()
    event_host = parsed.netloc

    for letter in list(string.ascii_uppercase) + ["num"]:
        page_url = base + letter_param.format(letter=letter)
        try:
            r = requests.get(page_url, headers=HEADERS, timeout=15)
            soup = BeautifulSoup(r.text, "html.parser")
        except Exception:
            continue

        for row in soup.find_all(["div", "li", "article"], class_=re.compile(
            r"exhibitor|company|stand", re.I
        )):
            name_tag = row.find(["h2", "h3", "h4", "strong"])
            if not name_tag:
                continue
            name = name_tag.get_text(strip=True)
            if not name or name in seen_names:
                continue
            seen_names.add(name)

            website = ""
            for a in row.find_all("a", href=True):
                href = a["href"].strip()
                prev_label = a.find_previous("label")
                if prev_label and "website" in prev_label.get_text(strip=True).lower():
                    website = href
                    break
                if href.startswith("http") and event_host not in href:
                    domain = clean_domain(href)
                    if domain and not any(ex in domain for ex in EXCLUDED_DOMAINS):
                        website = href
                        break

            all_exhibitors.append({
                "name": name,
                "website": website,
                "domain": clean_domain(website),
            })

            if limit and len(all_exhibitors) >= limit:
                return all_exhibitors

        time.sleep(0.2)

    return all_exhibitors


def _parse_finderr_payload(data) -> list[dict]:
    """Normalize Finderr API / network JSON into exhibitor rows."""
    rows: list[dict] = []

    def add_row(name: str, website: str = "") -> None:
        name = (name or "").strip()
        if not name or len(name) < 2:
            return
        rows.append({
            "name": name,
            "website": website,
            "domain": clean_domain(website),
        })

    if isinstance(data, list):
        for item in data:
            if isinstance(item, dict):
                add_row(
                    item.get("name") or item.get("companyName") or item.get("Exhi_Name", ""),
                    item.get("website") or item.get("url") or item.get("WebSite", "") or "",
                )
        return rows

    if not isinstance(data, dict):
        return rows

    for key in ("data", "results", "items", "exhibitors", "companies", "hits"):
        block = data.get(key)
        if isinstance(block, list):
            for item in block:
                if isinstance(item, dict):
                    add_row(
                        item.get("name") or item.get("companyName") or item.get("Exhi_Name", ""),
                        item.get("website") or item.get("url") or item.get("WebSite", "") or "",
                    )
            if rows:
                return rows

    return rows


def extract_finderr(url: str, limit: int | None = None) -> list[dict]:
    from playwright.sync_api import sync_playwright

    captured: list = []
    results: list[dict] = []
    seen: set[str] = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        def handle_response(response):
            req_url = response.url.lower()
            if "catalog/search" not in req_url and "catalog/get" not in req_url:
                return
            try:
                if response.status != 200:
                    return
                body = response.json()
                captured.append(body)
            except Exception:
                pass

        page.on("response", handle_response)
        page.goto(url, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_timeout(4000)

        for selector in [
            "button:has-text('Accept')",
            "button:has-text('Accept all')",
            ".p-paginator-next",
        ]:
            try:
                page.click(selector, timeout=2000)
                page.wait_for_timeout(1000)
                break
            except Exception:
                pass

        max_scrolls = 8 if limit else 40
        prev_count = 0
        stall = 0
        for _ in range(max_scrolls):
            for payload in captured:
                for row in _parse_finderr_payload(payload):
                    if row["name"] not in seen:
                        seen.add(row["name"])
                        results.append(row)
                        if limit and len(results) >= limit:
                            break
                if limit and len(results) >= limit:
                    break
            if limit and len(results) >= limit:
                break

            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(1500)
            try:
                page.click(".p-paginator-next:not(.p-disabled)", timeout=1000)
                page.wait_for_timeout(1500)
            except Exception:
                pass

            if len(results) == prev_count:
                stall += 1
                if stall >= 3:
                    break
            else:
                stall = 0
                prev_count = len(results)

        if not results:
            soup = BeautifulSoup(page.content(), "html.parser")
            for card in soup.find_all(
                ["app-standalone-catalog-company-list-item", "div", "article", "li"],
                class_=re.compile(r"company|exhibitor|catalog", re.I),
            ):
                name_tag = card.find(["h2", "h3", "h4", "strong", "span"])
                if not name_tag:
                    continue
                name = name_tag.get_text(strip=True)
                if not name or name in seen or len(name) < 2:
                    continue
                seen.add(name)
                link = card.find("a", href=True)
                website = link["href"] if link and link["href"].startswith("http") else ""
                results.append({
                    "name": name,
                    "website": website,
                    "domain": clean_domain(website),
                })
                if limit and len(results) >= limit:
                    break

        browser.close()

    return _cap(results, limit)


def extract_infinite_scroll(url: str, limit: int | None = None) -> list[dict]:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=60000)

        for selector in [
            "button:has-text('Accept all')",
            "button:has-text('Accepteer')",
            "button:has-text('Accept')",
            "#cookie-accept",
        ]:
            try:
                page.click(selector, timeout=2000)
                break
            except Exception:
                pass

        time.sleep(2)
        prev_height = 0
        stall_count = 0
        max_scrolls = 5 if limit else 50

        for _ in range(max_scrolls):
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(1.5)
            height = page.evaluate("document.body.scrollHeight")
            if height == prev_height:
                stall_count += 1
                if stall_count >= 3:
                    break
            else:
                stall_count = 0
                prev_height = height

        soup = BeautifulSoup(page.content(), "html.parser")
        browser.close()

    results = []
    seen = set()
    for card in soup.find_all(["div", "article", "li"], class_=re.compile(
        r"exhibitor|company|card", re.I
    )):
        name_tag = card.find(["h2", "h3", "h4", "strong"])
        link_tag = card.find("a", href=True)
        if not name_tag:
            continue
        name = name_tag.get_text(strip=True)
        if not name or name in seen:
            continue
        seen.add(name)
        website = link_tag["href"] if link_tag else ""
        results.append({
            "name": name,
            "website": website,
            "domain": clean_domain(website),
        })
        if limit and len(results) >= limit:
            break

    return results


def resolve_domain_via_serper(company_name: str) -> str:
    api_key = os.environ.get("SERPER_API_KEY")
    if not api_key:
        return ""
    try:
        r = requests.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json={"q": f'"{company_name}" official website', "num": 5},
            timeout=15,
        )
        for result in r.json().get("organic", []):
            link = result.get("link", "")
            if not any(ex in link for ex in SERPER_EXCLUDED):
                return clean_domain(link)
    except Exception:
        pass
    return ""


def enrich_with_serper(results: list[dict], limit: int | None = None) -> list[dict]:
    capped = _cap(results, limit) if limit else results
    enriched = []
    for i, row in enumerate(capped):
        domain = row.get("domain") or clean_domain(row.get("website", ""))
        if not domain:
            domain = resolve_domain_via_serper(row["name"])
            time.sleep(0.2)
        enriched.append({**row, "domain": domain})
    return enriched
