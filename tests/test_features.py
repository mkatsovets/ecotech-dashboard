"""Export (xlsx/csv), Telegram notification text and sending, social card tags."""
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.admin import make_router
from app.db import Repo, load_seed
from app.notify import build_message
from app.waterfall import tiers_from_config

ROOT = Path(__file__).resolve().parent.parent
AUTH = ("admin", "s3cret")


@pytest.fixture()
def site(monkeypatch):
    from app import api
    return TestClient(api.app)


# --- export ----------------------------------------------------------------------------------------
def _wb(site, query):
    from openpyxl import load_workbook
    r = site.get("/api/export" + query)
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"]
    assert ".xlsx" in r.headers["content-disposition"]
    return load_workbook(io.BytesIO(r.content))


def test_export_is_one_workbook_opening_on_the_clicked_table(site):
    names = ["Виплати", "Квартали", "Звіти", "Про файл"]
    for table, sheet in (("payments", "Виплати"), ("quarters", "Квартали"), ("reports", "Звіти")):
        wb = _wb(site, f"?table={table}")
        assert wb.sheetnames == names                                  # the same file every time
        assert wb.active.title == sheet                                # only the opening tab differs
        assert [ws.title for ws in wb.worksheets if ws.sheet_view.tabSelected] == [sheet]
    assert _wb(site, "").active.title == "Виплати"
    wb = _wb(site, "?table=payments")
    assert wb["Виплати"].max_row >= 2 and wb["Виплати"]["D2"].number_format == "#,##0.00"   # numbers, not text


def test_export_rejects_bad_params(site):
    assert site.get("/api/export?table=secrets").status_code == 422


def test_export_follows_investor_parameters(site):
    def cash(amount):
        return _wb(site, f"?table=payments&amount={amount}")["Виплати"]["D2"].value
    assert cash(50000) == pytest.approx(2 * cash(25000), rel=1e-6)


def test_page_has_small_download_button_per_table(site):
    html = site.get("/").text
    for t in ("quarters", "payments", "reports"):
        assert f'data-t="{t}"' in html
    assert "fmt=csv" not in html


# --- telegram ----------------------------------------------------------------------------------------
def test_message_text(cfg):
    repo = Repo(":memory:")
    load_seed(repo, cfg["id"], ROOT / "data" / "seed" / "eti1.yaml")
    r = repo.get_row("report", cfg["id"], "2026-09")
    msg = build_message(r, cfg, tiers_from_config(cfg["tiers"]), "https://example.org")
    assert "01.09.2026 – 30.09.2026" in msg and "4 116 477 грн" in msg and "$25 000" in msg
    assert "борг УкрЕнерго 703 545 грн" in msg and msg.endswith("https://example.org")
    assert "27.10.2026" in msg                                     # the payout date stored with the report
    msg2 = build_message({**r, "pay_date": None}, cfg, tiers_from_config(cfg["tiers"]))
    assert "25.10.2026" in msg2 and "Деталі" not in msg2          # no date -> period end + 25 days; no link without URL


@pytest.fixture()
def tg(cfg, tmp_path):
    repo = Repo(":memory:")
    load_seed(repo, cfg["id"], ROOT / "data" / "seed" / "eti1.yaml")
    sent, state = [], {"on": True}
    app = FastAPI()
    app.include_router(make_router(repo, cfg, tmp_path / "u", lambda: "s3cret", lambda: None, None,
                                   telegram_send=sent.append, telegram_enabled=lambda: state["on"]))
    return SimpleNamespace(client=TestClient(app), sent=sent, state=state, repo=repo, pid=cfg["id"])


def test_notify_preview_and_send(tg):
    h = {"X-Admin": "1"}
    assert tg.client.get("/api/admin/notify/preview?key=2026-09").status_code == 401
    p = tg.client.get("/api/admin/notify/preview?key=2026-09", auth=AUTH).json()
    assert p["enabled"] and "Нараховано інвесторам" in p["text"] and tg.sent == []      # preview sends nothing
    assert tg.client.post("/api/admin/notify", json={"key": "2026-09"}, headers=h).status_code == 401
    assert tg.client.post("/api/admin/notify", json={"key": "2026-09"}, headers=h, auth=AUTH).json() == {"sent": True}
    assert tg.sent == [p["text"]]
    assert tg.repo.audit_tail(tg.pid)[0]["action"] == "notify"


def test_notify_disabled_and_unknown_report(tg):
    h = {"X-Admin": "1"}
    assert tg.client.get("/api/admin/notify/preview?key=nope", auth=AUTH).status_code == 404
    tg.state["on"] = False
    r = tg.client.post("/api/admin/notify", json={"key": "2026-09"}, headers=h, auth=AUTH)
    assert r.status_code == 503 and tg.sent == []


def test_notify_telegram_error_is_reported(cfg, tmp_path):
    repo = Repo(":memory:")
    load_seed(repo, cfg["id"], ROOT / "data" / "seed" / "eti1.yaml")
    def boom(_):
        raise RuntimeError("Telegram відхилив запит (400): chat not found")
    app = FastAPI()
    app.include_router(make_router(repo, cfg, tmp_path / "u", lambda: "s3cret", lambda: None, None,
                                   telegram_send=boom, telegram_enabled=lambda: True))
    r = TestClient(app).post("/api/admin/notify", json={"key": "2026-09"}, headers={"X-Admin": "1"}, auth=AUTH)
    assert r.status_code == 502 and "chat not found" in r.json()["detail"]
    assert all(a["action"] != "notify" for a in repo.audit_tail(cfg["id"]))     # a failed send is not logged as sent


# --- social card -------------------------------------------------------------------------------------
def test_social_card_tags(site, monkeypatch):
    monkeypatch.setenv("PUBLIC_URL", "https://ecotech-dashboard.pp.ua")
    html = site.get("/").text
    assert 'property="og:image" content="https://ecotech-dashboard.pp.ua/og.png"' in html
    assert 'name="twitter:card" content="summary_large_image"' in html
    r = site.get("/og.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG"


def test_social_card_falls_back_to_request_host(site, monkeypatch):
    monkeypatch.delenv("PUBLIC_URL", raising=False)
    assert 'content="http://testserver/og.png"' in site.get("/").text


def test_telegram_channel_button(site, monkeypatch):
    monkeypatch.setenv("TELEGRAM_CHANNEL_URL", "https://t.me/ecotech_news")
    assert "Сповіщати про нові звіти" in site.get("/").text
    monkeypatch.setenv("TELEGRAM_CHANNEL_URL", "javascript:alert(1)")
    assert "Сповіщати про нові звіти" not in site.get("/").text


def test_favicon_everywhere(site):
    for path in ("/", "/privacy"):
        assert 'rel="icon" type="image/png" href="/logo.png"' in site.get(path).text, path
    assert 'rel="icon" type="image/png" href="/logo.png"' in (ROOT / "app" / "static" / "admin.html").read_text(encoding="utf-8")
    for path in ("/logo.png", "/favicon.ico"):
        r = site.get(path)
        assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
