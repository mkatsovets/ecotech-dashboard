"""FastAPI app: public read-only dashboard + JSON API."""
from __future__ import annotations

import os
from datetime import date
from pathlib import Path

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, Response, HTMLResponse, PlainTextResponse

from .admin import make_router as make_admin_router
from .db import Repo, load_config, load_seed
from .fx import FxService
from .export import to_xlsx
from .extras import ads_txt, render_index
from .service import build_dashboard

ROOT = Path(__file__).resolve().parent.parent
PROJECT = os.environ.get("ECOTECH_PROJECT", "eti1")
DB_PATH = Path(os.environ.get("ECOTECH_DB", ROOT / "data" / "ecotech.db"))

cfg = load_config(ROOT / "config" / "projects" / f"{PROJECT}.yaml")
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
repo = Repo(DB_PATH)
load_seed(repo, cfg["id"], ROOT / "data" / "seed" / f"{PROJECT}.yaml")

app = FastAPI(title="Ecotech Invest dashboard")
app.include_router(make_admin_router(repo, cfg, DB_PATH.parent / "uploads"))


@app.get("/api/dashboard")
def dashboard(amount: float | None = Query(None, gt=0, le=1e9),
              share: float | None = Query(None, gt=0, le=1),
              start: date | None = None,
              valuation: float | None = Query(None, ge=0, le=1e10)):
    today = date.today()
    fx = FxService(repo, kind=cfg["fx"]["investor_kind"], today=today)
    return build_dashboard(repo, fx, cfg, today, amount, share, start, valuation)


@app.get("/api/export")
def export(table: str | None = Query(None, pattern="^(payments|quarters|reports)$"),
           amount: float | None = Query(None, gt=0, le=1e9),
           share: float | None = Query(None, gt=0, le=1),
           start: date | None = None,
           valuation: float | None = Query(None, ge=0, le=1e10)):
    """One Excel workbook with all tables; `table` only picks the sheet that opens first."""
    today = date.today()
    fx = FxService(repo, kind=cfg["fx"]["investor_kind"], today=today)
    D = build_dashboard(repo, fx, cfg, today, amount, share, start, valuation)
    name = f"ecotech-{PROJECT}-{today.isoformat()}.xlsx"
    return Response(to_xlsx(D, table), headers={"Content-Disposition": f'attachment; filename="{name}"'},
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/healthz")
def healthz():
    repo.conn.execute("SELECT 1")  # DB reachable
    return {"status": "ok"}


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return render_index(ROOT / "app" / "static" / "index.html", str(request.base_url))


@app.get("/privacy", response_class=FileResponse)
def privacy():
    return FileResponse(ROOT / "app" / "static" / "privacy.html")


@app.get("/logo.png")
@app.get("/favicon.ico")
def logo():
    return FileResponse(ROOT / "app" / "static" / "logo.png", media_type="image/png")


@app.get("/og.png")
def og_image():
    return FileResponse(ROOT / "app" / "static" / "og.png", media_type="image/png")


@app.get("/ads.txt", response_class=PlainTextResponse)
def ads():
    return ads_txt()
