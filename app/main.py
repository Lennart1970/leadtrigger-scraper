from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.scraper import scrape_event

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(title="Leadtrigger Exhibitor Scraper", version="1.0.0")


class ScrapeRequest(BaseModel):
    url: str
    pilot: bool = True
    enrich: bool = True


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/scrape")
def api_scrape(body: ScrapeRequest):
    url = body.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL is required")

    try:
        return scrape_event(url, pilot=body.pilot, enrich=body.enrich)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.post("/api/scrape/csv")
def api_scrape_csv(body: ScrapeRequest):
    data = api_scrape(body)
    return PlainTextResponse(
        content=data["csv"],
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="exhibitors.csv"'},
    )


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
