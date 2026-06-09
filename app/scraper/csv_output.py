import csv
import io
import re


def clean_domain(url: str) -> str:
    if not url:
        return ""
    url = re.sub(r"^https?://", "", url.lower().strip())
    url = re.sub(r"^www\.", "", url)
    return url.split("/")[0].split("?")[0]


def to_apollo_csv(results: list[dict], default_stage: str = "Cold") -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["Account Name", "Account Stage", "Account Website"])
    for r in results:
        domain = r.get("domain") or clean_domain(r.get("website", ""))
        website = f"www.{domain}" if domain and not domain.startswith("www.") else domain
        stage = r.get("stage", default_stage)
        writer.writerow([r.get("name", ""), stage, website])
    return buffer.getvalue()
