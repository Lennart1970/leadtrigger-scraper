import re

import requests

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; LeadtriggerScraper/1.0)"}


def detect_pattern(url: str) -> str:
    if "finderr.cloud" in url.lower():
        return "tier_8_finderr"

    try:
        r = requests.get(url, timeout=10, headers=HEADERS, allow_redirects=True)
        html = r.text
    except Exception:
        return "tier_6_cloudflare"

    lower = html.lower()
    if "just a moment" in lower or "enable javascript and cookies" in lower:
        return "tier_6_cloudflare"
    if "algolia" in lower or "x-algolia-application-id" in lower:
        return "tier_1_algolia"
    if "__next_data__" in lower:
        return "tier_2_nextjs"
    if re.search(r'<iframe[^>]+src=["\']https?://', html, re.IGNORECASE):
        return "tier_3_iframe"
    if re.search(r"qchar=[A-Za-z]|letter=[A-Za-z]|[?&]char=[A-Za-z]", html):
        return "tier_4_az_tabs"

    host = url.split("/")[2]
    external_links = re.findall(
        rf'<a[^>]+href=["\']https?://(?!{re.escape(host)})', html
    )
    if len(external_links) > 10:
        return "tier_5_static_html"

    return "tier_7_infinite_scroll"
