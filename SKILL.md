---
name: exhibitor-domain-scraper
description: Scrapes exhibitor names from a given event URL and enriches them with their official website domains using the Serper API. Use this skill when you need to extract a list of companies and their domains from an event or conference exhibitor page.
---

# Exhibitor Domain Scraper Skill

A comprehensive, tiered intelligence system for extracting exhibitor company names and website domains from any trade show or conference webpage. Battle-tested across six real events: **CUE 2026** (251 exhibitors), **Horecava 2026** (664), **ISC West 2026** (818), **WindEurope Annual 2026** (578), **METS Trade 2025** (228), and **Automate Show 2026** (1,165).

The skill covers the full spectrum of website architectures — from a 3-second Algolia API call to a 20-minute Cloudflare-protected profile page scrape — and includes a smart discovery system to find the exhibitor page before any scraping begins.

---

## Architecture Overview

```
Step 0: Discovery        → Find the exhibitor list URL (4-layer heuristic)
Step 1: Pattern Detection → Identify which of 10 patterns the page uses
Step 2: Pilot (10 items) → Validate extraction quality before full run
Step 3: Pagination Audit → Determine total count and page structure
Step 4: Full Scrape      → Extract all exhibitors with domains
Step 5: Apollo Output    → Format as Apollo-compatible CSV
```

---

## Step 0 — Discovery: Finding the Exhibitor Page

The exhibitor list is often not linked prominently. Use this 4-layer cascade, stopping at the first match.

### Layer 1 — Sitemap Parsing (~1 second)

```python
import requests, re

def find_via_sitemap(base_url: str) -> str:
    """Fetch sitemap.xml and search for exhibitor-related URLs."""
    KEYWORDS = [
        "exhibitor", "exposant", "aussteller", "deelnemer", "sponsor",
        "directory", "floorplan", "participant", "brand", "company",
        "exposanten", "deelnemers", "ausstellerliste"
    ]
    try:
        r = requests.get(f"{base_url}/sitemap.xml", timeout=10,
                         headers={"User-Agent": "Mozilla/5.0"})
        urls = re.findall(r'<loc>(.*?)</loc>', r.text)
        for url in urls:
            if any(kw in url.lower() for kw in KEYWORDS):
                return url
    except Exception:
        pass
    return ""
```

### Layer 2 — Homepage Link Harvesting (~2 seconds)

```python
from bs4 import BeautifulSoup

def find_via_homepage(base_url: str) -> str:
    """Score all homepage links and return the best exhibitor candidate."""
    HIGH_ANCHOR = ["exhibitor", "exposant", "deelnemer", "aussteller",
                   "who is exhibiting", "floor plan", "brands", "directory",
                   "participant", "sponsors", "exposantenlijst"]
    HIGH_HREF   = ["/exhibitors", "/directory", "/sponsors", "/floor-plan",
                   "/brands", "/exposanten", "/deelnemers", "/aussteller"]

    r = requests.get(base_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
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
            best_url = a["href"] if a["href"].startswith("http") else base_url + a["href"]

    return best_url if best_score >= 2 else ""
```

### Layer 3 — Search Engine Dork (Escape Hatch)

Use when the site is a heavy SPA and links are not in the DOM, or the directory is on a third-party subdomain.

```python
import os, requests

def find_via_serper(domain: str) -> str:
    """Use Serper to find the exhibitor list URL."""
    r = requests.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": os.environ["SERPER_API_KEY"], "Content-Type": "application/json"},
        json={"q": f'site:{domain} exhibitors OR "exhibitor list" OR "deelnemers" OR "exposanten"', "num": 5}
    )
    for result in r.json().get("organic", []):
        link = result.get("link", "")
        if domain in link:
            return link
    return ""
```

### Layer 4 — Iframe Detection

```python
def find_via_iframe(page_url: str) -> str:
    """Check if the exhibitor page embeds an iframe pointing to a subdomain."""
    r = requests.get(page_url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
    soup = BeautifulSoup(r.text, "html.parser")
    iframe = soup.find("iframe")
    if iframe and iframe.get("src"):
        return iframe["src"]  # Recurse: treat this as the real target URL
    return ""
```

> **Real example — WindEurope 2026**: The main exhibitor page at `windeurope.org/annual2026/exhibition/exhibitor-list/` embedded an iframe pointing to `annual2026.windeurope.org/edirectory/list` — a completely separate subdomain with its own A-Z navigation.

---

## Step 1 — Pattern Detection

Run this detection cascade on the target URL before writing any scraper. It determines which tier to use.

```python
import requests, re

def detect_pattern(url: str) -> str:
    """Detect the page pattern and return the recommended extraction tier."""
    try:
        r = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"}, allow_redirects=True)
        html = r.text
        headers = r.headers
    except Exception:
        return "tier_6_cloudflare"  # If requests fails entirely, assume CF

    # Cloudflare challenge
    if "just a moment" in html.lower() or "enable javascript and cookies" in html.lower():
        return "tier_6_cloudflare"

    # Algolia
    if "algolia" in html.lower() or "x-algolia-application-id" in html.lower():
        return "tier_1_algolia"

    # Next.js __NEXT_DATA__
    if "__next_data__" in html.lower():
        return "tier_2_nextjs"

    # Iframe
    if re.search(r'<iframe[^>]+src=["\']https?://', html, re.IGNORECASE):
        return "tier_3_iframe"

    # A-Z tab filter
    if re.search(r'qchar=[A-Za-z]|letter=[A-Za-z]|[?&]char=[A-Za-z]', html):
        return "tier_4_az_tabs"

    # Static HTML with external links
    external_links = re.findall(r'<a[^>]+href=["\']https?://(?!' + re.escape(url.split('/')[2]) + r')', html)
    if len(external_links) > 10:
        return "tier_5_static_html"

    # Infinite scroll SPA (JS-rendered, no content in source)
    return "tier_7_infinite_scroll"
```

---

## Tier 1 — Algolia API

**When**: Source contains `algolia` or `X-Algolia-Application-Id`. Common on Reed Exhibitions, Informa, Clarion events.
**Speed**: Seconds. **Real example**: ISC West 2026 — 818 exhibitors in ~3 seconds.

### Finding the Index Name and Filters

Use Playwright to intercept the actual Algolia network request:

```python
from playwright.sync_api import sync_playwright
import json

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    captured = {}

    def handle_request(request):
        if "algolia.net" in request.url and request.method == "POST":
            try:
                body = request.post_data_json
                captured["url"] = request.url
                captured["body"] = body
                captured["headers"] = dict(request.headers)
            except Exception:
                pass

    page.on("request", handle_request)
    page.goto(url, wait_until="networkidle", timeout=30000)
    print(json.dumps(captured, indent=2))
    browser.close()

# From the output, extract:
# APP_ID    → from URL: {APP_ID}-dsn.algolia.net
# API_KEY   → from headers: X-Algolia-API-Key
# INDEX     → from body: requests[0].indexName
# FILTERS   → from body: requests[0].params.filters
#             e.g. "eventEditionId=eve-656e9625-bc89-4229-a1ee-7c2c8ab7f512"
```

### Fetching All Records

```python
import requests, math

APP_ID  = "YOUR_APP_ID"
API_KEY = "YOUR_API_KEY"
INDEX   = "evt-XXXXXXXX-index"
FILTERS = "eventEditionId=eve-XXXXXXXX"

ALGOLIA_URL = f"https://{APP_ID}-dsn.algolia.net/1/indexes/{INDEX}/query"
HEADERS = {
    "X-Algolia-Application-Id": APP_ID,
    "X-Algolia-API-Key": API_KEY,
    "Content-Type": "application/json"
}

# Step 1: Get total count
r = requests.post(ALGOLIA_URL, headers=HEADERS,
                  json={"query": "", "filters": FILTERS, "hitsPerPage": 1})
total = r.json()["nbHits"]
pages = math.ceil(total / 100)
print(f"Total: {total} exhibitors across {pages} pages")

# Step 2: Fetch all pages
all_hits = []
for page_num in range(pages):
    r = requests.post(ALGOLIA_URL, headers=HEADERS,
                      json={"query": "", "filters": FILTERS,
                            "hitsPerPage": 100, "page": page_num})
    all_hits.extend(r.json()["hits"])

# Step 3: Extract name and website
results = []
for hit in all_hits:
    name    = hit.get("name") or hit.get("companyName") or hit.get("exhibitorName", "")
    website = hit.get("website") or hit.get("url") or hit.get("websiteUrl", "")
    country = hit.get("country") or hit.get("countryCode", "")
    results.append({"name": name, "website": website, "country": country})

print(f"Extracted {len(results)} exhibitors")
```

---

## Tier 2 — Next.js `__NEXT_DATA__`

**When**: Source contains `__NEXT_DATA__`. Common on RAI Amsterdam (METS Trade), modern event platforms.
**Speed**: Seconds.

```python
import requests, json, re

def extract_nextjs_data(url: str) -> list:
    html = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}).text
    match = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.DOTALL)
    if not match:
        return []

    data = json.loads(match.group(1))

    # Inspect the structure first — print top-level keys
    props = data.get("props", {}).get("pageProps", {})
    print("Top-level pageProps keys:", list(props.keys()))

    # Common paths to exhibitor arrays:
    exhibitors = (
        props.get("exhibitors") or
        props.get("companies") or
        props.get("initialData", {}).get("exhibitors") or
        props.get("data", {}).get("exhibitors") or
        []
    )

    results = []
    for ex in exhibitors:
        name    = ex.get("name") or ex.get("companyName", "")
        website = ex.get("website") or ex.get("url") or ex.get("websiteUrl", "")
        results.append({"name": name, "website": website})

    return results
```

> **Pagination note**: If `props` contains `totalCount` or `pagination.total` and the list is truncated, look for the underlying REST/GraphQL API endpoint in the JS bundle (`/_next/static/chunks/pages/`). The API is usually at `/api/exhibitors?page=2` or a similar pattern.

---

## Tier 3 — Iframe + Subdomain edirectory

**When**: The exhibitor page embeds an `<iframe>` pointing to a subdomain platform.
**Speed**: Seconds (then recurse with the iframe URL using the appropriate tier).

```python
import requests
from bs4 import BeautifulSoup

def resolve_iframe(page_url: str) -> str:
    """Extract the iframe src and return it as the real target URL."""
    r = requests.get(page_url, headers={"User-Agent": "Mozilla/5.0"})
    soup = BeautifulSoup(r.text, "html.parser")

    for iframe in soup.find_all("iframe"):
        src = iframe.get("src", "")
        if src and src.startswith("http"):
            print(f"Found iframe: {src}")
            return src  # Re-run pattern detection on this URL

    return ""
```

> **Real example — WindEurope 2026**: `windeurope.org/annual2026/exhibition/exhibitor-list/` → iframe at `annual2026.windeurope.org/edirectory/list` → detected as A-Z tabs (Tier 4).

---

## Tier 4 — A-Z Tab Filter

**When**: Directory split by first letter. URL pattern: `?qchar=A`, `?letter=A`, `#A`.
**Speed**: ~30 seconds. **Real example**: WindEurope edirectory — 578 exhibitors.

```python
import requests, string, time
from bs4 import BeautifulSoup

BASE_URL    = "https://annual2026.windeurope.org/edirectory/list"
LETTER_PARAM = "?type=exb&qchar={letter}"  # Adjust per site

def scrape_az(base_url: str, letter_param: str) -> list:
    all_exhibitors = []
    seen_names = set()

    letters = list(string.ascii_uppercase) + ["num"]  # Add "all" if the site supports it

    for letter in letters:
        url = base_url + letter_param.format(letter=letter)
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15)
            soup = BeautifulSoup(r.text, "html.parser")
        except Exception:
            continue

        # --- Adjust selectors to match the target site ---
        # WindEurope edirectory uses div.exhibitorStandDetails
        for row in soup.find_all("div", class_="exhibitorStandDetails"):
            name_tag = row.find("h3") or row.find("strong") or row.find("h2")
            if not name_tag:
                continue
            name = name_tag.get_text(strip=True)
            if name in seen_names:
                continue
            seen_names.add(name)

            # IMPORTANT: Website may be in a hidden Contact tab, not the main row.
            # Always scan ALL <a> tags within the exhibitor container.
            website = ""
            for a in row.find_all("a", href=True):
                href = a["href"].strip()
                # Look for a <label>Website:</label> immediately before the link
                prev_label = a.find_previous("label")
                if prev_label and "website" in prev_label.get_text(strip=True).lower():
                    website = href
                    break
                # Fallback: any external https link that isn't the event site
                if href.startswith("https://") and base_url.split("/")[2] not in href:
                    website = href
                    break

            all_exhibitors.append({"name": name, "website": website})

        time.sleep(0.3)  # Be polite

    return all_exhibitors
```

> **Key insight from WindEurope**: The website URL was inside a **collapsed Contact tab** (`id="contact_XXXXX"`), not in the main visible row. Always check ALL `<a>` tags within the exhibitor container, not just visible ones. Look for `<label>Website:</label>` immediately before the link.

---

## Tier 5 — Static HTML (Server-Rendered)

**When**: All exhibitors rendered server-side in plain HTML. External `<a>` tags present in source.
**Speed**: Seconds.

```python
import requests
from bs4 import BeautifulSoup
from urllib.parse import urlparse

EXCLUDED_DOMAINS = {
    "linkedin.com", "twitter.com", "x.com", "facebook.com", "instagram.com",
    "youtube.com", "wikipedia.org", "bloomberg.com", "crunchbase.com"
}

def scrape_static_html(url: str) -> list:
    r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"})
    soup = BeautifulSoup(r.text, "html.parser")
    event_domain = urlparse(url).netloc

    results = []
    seen = set()

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        name = a.get_text(strip=True)

        if not href.startswith("http"):
            continue
        link_domain = urlparse(href).netloc.replace("www.", "")
        if link_domain == event_domain.replace("www.", ""):
            continue
        if any(ex in link_domain for ex in EXCLUDED_DOMAINS):
            continue
        if len(name) < 2 or name in seen:
            continue

        seen.add(name)
        results.append({"name": name, "website": href, "domain": link_domain})

    return results
```

**Pagination**: Check for `<a rel="next">`, `?page=2` query params, or `"Showing X of Y results"` text. Follow all pages before declaring complete.

---

## Tier 6 — Cloudflare-Protected SPA with Profile Pages

**When**: `curl` or `requests` returns a Cloudflare challenge. The main list has no website links — each company has an individual profile page containing the domain.
**Speed**: ~1 second per company. **Real example**: Automate Show 2026 — 1,165 exhibitors, 100% domain coverage, ~20 minutes.

> **Detection**: Response contains `"Just a moment"`, `"Enable JavaScript and cookies"`, or `cf-ray` in headers. Do NOT attempt further `requests`-based scraping — go directly to this tier.

### Step 1: Extract All Profile URLs via Browser

Use the browser tool to navigate to the exhibitor list, then save the full page HTML. Parse with BeautifulSoup:

```python
from bs4 import BeautifulSoup
import re

# Assumes the page HTML has been saved to saved_page.html
# (use browser_view tool to get the HTML, then save it)
with open("saved_page.html") as f:
    html = f.read()

soup = BeautifulSoup(html, "html.parser")
profiles = []
seen_slugs = set()

for a in soup.find_all("a", href=True):
    href = a["href"]
    name = a.get_text(strip=True)

    # Match profile URL pattern: /exhibitors/{slug}
    # Adjust regex to match the site's URL structure
    match = re.search(r'/exhibitors/([a-z0-9\-]+)$', href)
    if not match:
        continue

    slug = match.group(1)
    # Exclude list/navigation pages
    if slug in {"list", "news", "hiring", "search", "map"}:
        continue
    if slug in seen_slugs or not name or len(name) < 2:
        continue

    seen_slugs.add(slug)
    full_url = "https://www.example.com" + href if href.startswith("/") else href
    profiles.append({"name": name.strip(), "profile_url": full_url})

print(f"Found {len(profiles)} exhibitor profiles")
```

### Step 2: Scrape Each Profile Page with Playwright

```python
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
import json, time, os

EXCLUDED_DOMAINS = {
    "linkedin.com", "twitter.com", "x.com", "facebook.com", "instagram.com",
    "youtube.com", "mapyourshow.com", "hsforms.com", "hubspot.com",
    "cloudflare.com", "accessibe.com", "xpressreg.net", "vimeo.com",
    "wistia.com", "robotics.org"
}
SKIP_STRINGS = ["hsforms", "xpressreg", "mapyourshow", "accessibe", "hubspot", "cloudflare"]

def clean_domain(url: str) -> str:
    import re
    url = re.sub(r'^https?://', '', url.lower().strip())
    url = re.sub(r'^www\.', '', url)
    return url.split('/')[0].split('?')[0]

PROGRESS_FILE = "progress.json"
BASE_DOMAIN   = "www.example.com"  # The event site domain to exclude

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(
        user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    )
    page = context.new_page()

    # CRITICAL: Load the main exhibitor list page FIRST.
    # This establishes the Cloudflare session cookie that allows
    # subsequent profile page requests to succeed without challenges.
    print("Establishing Cloudflare session...")
    page.goto(f"https://{BASE_DOMAIN}/exhibitors", wait_until="domcontentloaded", timeout=30000)
    time.sleep(2)

    # Load existing progress (resume capability)
    existing = {}
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE) as f:
            for r in json.load(f):
                existing[r["profile_url"]] = r
        print(f"Resuming from {len(existing)} already scraped")

    results = list(existing.values())
    todo = [p for p in profiles if p["profile_url"] not in existing]
    print(f"Remaining: {len(todo)}")

    for i, profile in enumerate(todo):
        try:
            # Use domcontentloaded — NOT networkidle (too slow on heavy pages)
            page.goto(profile["profile_url"], wait_until="domcontentloaded", timeout=20000)
        except Exception:
            results.append({**profile, "domain": "", "website": ""})
            continue

        soup = BeautifulSoup(page.content(), "html.parser")
        website = ""

        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            text = a.get_text(strip=True).lower()

            # Stop at the "Click Here to Contact" link — website always appears before it
            if "contact" in text and "click" in text:
                break

            if not href.startswith("http") or BASE_DOMAIN in href:
                continue

            domain = clean_domain(href)
            if not domain or "." not in domain:
                continue
            if any(ex in domain for ex in EXCLUDED_DOMAINS):
                continue
            if any(skip in href for skip in SKIP_STRINGS):
                continue

            website = href
            break

        domain = clean_domain(website)
        results.append({**profile, "domain": domain, "website": website})
        print(f"[{i+1}/{len(todo)}] {profile['name'][:45]:45s} {'✓ ' + domain if domain else '✗ no domain'}")

        # Save progress every 50 records
        if (i + 1) % 50 == 0:
            with open(PROGRESS_FILE, "w") as f:
                json.dump(results, f)
            print(f"  💾 Progress saved ({len(results)} total)")

        time.sleep(0.5)  # Polite delay

    browser.close()

# Final save
with open(PROGRESS_FILE, "w") as f:
    json.dump(results, f)

with_domain = sum(1 for r in results if r["domain"])
print(f"\nComplete: {len(results)} total, {with_domain} with domain ({100*with_domain//len(results)}%)")
```

> **Key insights from Automate Show 2026**:
> - Always load the **main exhibitor list page first** to establish the Cloudflare session cookie.
> - Use `wait_until="domcontentloaded"` — `"networkidle"` times out on heavy pages.
> - The website link appears **before** the "Click Here to Contact" link — stop iterating once you hit it.
> - Save progress every 50 records in case of interruption.
> - Add a 0.5s sleep between requests to avoid rate limiting.

---

## Tier 7 — Infinite Scroll SPA

**When**: React/Vue SPA that loads more cards as you scroll. No API shortcut, no Cloudflare.
**Speed**: 5–15 minutes. **Real example**: Horecava 2026 — 664 exhibitors.

```python
from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup
import time

def scrape_infinite_scroll(url: str, card_selector: str = None) -> list:
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(url, wait_until="domcontentloaded", timeout=30000)

        # Dismiss cookie banners
        for selector in ["button:has-text('Accept all')", "button:has-text('Accepteer')",
                         "button:has-text('Accept')", "#cookie-accept", ".cookie-accept"]:
            try:
                page.click(selector, timeout=2000)
                break
            except Exception:
                pass

        time.sleep(2)

        # Scroll to bottom in a loop until no new content loads
        prev_height = 0
        stall_count = 0
        while stall_count < 3:
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            time.sleep(2)
            height = page.evaluate("document.body.scrollHeight")
            if height == prev_height:
                stall_count += 1
            else:
                stall_count = 0
                prev_height = height

        # Extract all exhibitor cards
        soup = BeautifulSoup(page.content(), "html.parser")
        browser.close()

    # Parse cards — adjust selector to match the site
    results = []
    # Common patterns:
    # soup.find_all("div", class_="exhibitor-card")
    # soup.find_all("article", class_=re.compile("company|exhibitor"))
    # soup.find_all("li", attrs={"data-exhibitor": True})
    for card in soup.find_all("div", class_="exhibitor-card"):
        name_tag = card.find("h3") or card.find("h2") or card.find("strong")
        link_tag = card.find("a", href=True)
        if name_tag:
            name = name_tag.get_text(strip=True)
            website = link_tag["href"] if link_tag else ""
            results.append({"name": name, "website": website})

    return results
```

---

## Tier 8 — Serper Name-Only Fallback

**When**: The page contains only company names with no links, and no profile pages exist.
**Speed**: ~150ms per company. Use as last resort — slower and less accurate than direct extraction.

```python
import requests, os, time

SERPER_KEY = os.environ.get("SERPER_API_KEY")
EXCLUDED   = ["linkedin", "facebook", "twitter", "instagram", "youtube",
              "wikipedia", "bloomberg", "crunchbase", "glassdoor", "indeed"]

def resolve_domain_via_serper(company_name: str) -> str:
    """Find a company's official domain via Google search."""
    r = requests.post(
        "https://google.serper.dev/search",
        headers={"X-API-KEY": SERPER_KEY, "Content-Type": "application/json"},
        json={"q": f'"{company_name}" official website', "num": 5}
    )
    for result in r.json().get("organic", []):
        link = result.get("link", "")
        if not any(ex in link for ex in EXCLUDED):
            domain = link.replace("https://", "").replace("http://", "")
            domain = domain.replace("www.", "").split("/")[0]
            return domain
    return ""

def enrich_names_with_serper(names: list) -> list:
    results = []
    for i, name in enumerate(names):
        domain = resolve_domain_via_serper(name)
        results.append({"name": name, "domain": domain})
        print(f"[{i+1}/{len(names)}] {name[:40]:40s} {domain or '✗'}")
        time.sleep(0.2)  # Serper rate limit
    return results
```

---

## Step 3 — Pagination Audit

Run this **before** the full scrape to avoid silently missing pages.

| Pattern | Detection | Exhaustion Method |
|---|---|---|
| API `nbHits` / `total` | Parse first API response | `ceil(total / page_size)` loop |
| HTML "Showing X of Y" | Regex `(\d+)\s+of\s+(\d+)` | Derive page count, loop `?page=1..N` |
| `rel="next"` link | `<a rel="next">` or `<link rel="next">` | Follow chain until absent |
| Visible page numbers | Max number in pagination nav | Loop pages 1 to max |
| Infinite scroll | No total shown | Scroll until height stops growing |
| Profile page list | Count profile URLs on list page | That IS the total — no pagination needed |

**Count mismatch safety check**: After the full scrape, compare collected count to the advertised total. If collected < 80% of advertised → flag for review (likely a filter was active or session expired mid-scrape).

---

## Step 4 — 10-Exhibitor Pilot Protocol

Before committing to a full scrape of any new event, run this gate:

1. **Discover** the directory URL using the 4-layer heuristic
2. **Detect** the page pattern and select the matching tier
3. **Pilot** — run the extractor hard-capped at 10 results
4. **Score** — PASS if: 10/10 names found + ≥8/10 domains found + 0 social/platform domains
5. **Pagination audit** — determine total count and page structure (1–3 extra requests)
6. **Full scrape** — loop all pages, validate final count against advertised total

---

## Step 5 — Apollo CSV Output

All scrapers should output an Apollo-compatible CSV for direct upload.

```python
import csv, re

def clean_domain(url: str) -> str:
    if not url:
        return ""
    url = re.sub(r'^https?://', '', url.lower().strip())
    url = re.sub(r'^www\.', '', url)
    return url.split('/')[0].split('?')[0]

def write_apollo_csv(results: list, output_path: str, default_stage: str = "Cold"):
    """Write Apollo-compatible CSV: Account Name, Account Stage, Account Website."""
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["Account Name", "Account Stage", "Account Website"])
        for r in results:
            domain = r.get("domain") or clean_domain(r.get("website", ""))
            website = f"www.{domain}" if domain and not domain.startswith("www.") else domain
            stage = r.get("stage", default_stage)
            writer.writerow([r["name"], stage, website])
    print(f"Wrote {len(results)} rows to {output_path}")
```

**Apollo Account Stage mapping** (use when source data has priority/tier information):

| Source Label | Apollo Stage |
|---|---|
| Priority 1 / Hot | `Active Opportunity` |
| Priority 2 / Warm | `Cold` |
| Priority 3 / Low | `Cold` |
| Monitor / Watch | `Dead Opportunity` |
| Current client | `Current Client` |

---

## Pattern Reference Table

| # | Pattern | Detection Signal | Method | Speed | Real Example |
|---|---|---|---|---|---|
| 1 | **Algolia API** | `algolia` in source or network | Direct API call with intercepted key + index | Seconds | ISC West 2026 (818) |
| 2 | **Next.js `__NEXT_DATA__`** | `__NEXT_DATA__` in source | JSON parse from script tag | Seconds | METS Trade 2025 (228) |
| 3 | **Iframe + edirectory** | `<iframe>` in exhibitor page | Extract src, recurse | Seconds | WindEurope 2026 |
| 4 | **A-Z tab filter** | `?qchar=A` or `?letter=A` in URLs | Loop 26 letter requests | ~30s | WindEurope edirectory (578) |
| 5 | **Static HTML** | External `<a>` tags in source | BeautifulSoup extraction | Seconds | Small regional events |
| 6 | **Cloudflare SPA + profiles** | CF challenge on `curl` / `requests` | Playwright browser session + profile visits | ~1s/company | Automate Show 2026 (1,165) |
| 7 | **Infinite scroll SPA** | Empty source, JS-rendered cards | Playwright scroll-and-wait loop | 5–15 min | Horecava 2026 (664) |
| 8 | **Name-only (no links)** | No `<a>` tags near company names | Serper domain resolution | ~150ms/company | Fallback |
| 9 | **Login-gated** | Redirect to `/login` | Flag for manual review | Manual | — |
| 10 | **PDF only** | No web directory, only `.pdf` link | `pdfplumber` text extraction + Serper | ~10 min | — |

---

## Dependencies

```bash
sudo pip3 install playwright beautifulsoup4 requests
playwright install chromium
```

Environment variables required:
- `SERPER_API_KEY` — for Tier 8 (name-only fallback) and Layer 3 discovery
- `APOLLO_API_KEY` — for downstream Apollo enrichment (optional)
