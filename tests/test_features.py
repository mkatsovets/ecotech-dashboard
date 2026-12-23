"""Export (xlsx/csv), Telegram notification text and sending, social card tags."""
import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.admin import make_router
from app.bot import Bot, TelegramError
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
    assert "Орієнтовна дата виплати: 25.10.2026" in msg2 and "Дата виплати: 27.10.2026" in msg and "Деталі" not in msg2          # no date -> period end + 25 days; no link without URL


class FakeTelegram:
    """Stands in for the Bot API: records calls, can fail for chosen chats."""
    def __init__(self):
        self.calls, self.fail = [], {}

    def __call__(self, token, method, payload):
        self.calls.append((method, payload))
        err = self.fail.get(payload.get("chat_id"))
        if err:
            raise TelegramError("fail", err.get("code", 0), err.get("retry_after", 0))
        return {"url": ""} if method == "getWebhookInfo" else {}

    def texts(self, chat_id=None):
        return [p["text"] for m, p in self.calls if m == "sendMessage" and chat_id in (None, p["chat_id"])]


@pytest.fixture()
def tg(cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", "ecotech_bot")
    monkeypatch.setenv("PUBLIC_URL", "https://example.org")
    repo = Repo(":memory:")
    load_seed(repo, cfg["id"], ROOT / "data" / "seed" / "eti1.yaml")
    fake = FakeTelegram()
    bot = Bot(repo, cfg["id"], call=fake, sleep=lambda s: None)
    app = FastAPI()
    app.include_router(make_router(repo, cfg, tmp_path / "u", lambda: "s3cret", lambda: None, None, bot=bot))
    return SimpleNamespace(client=TestClient(app), fake=fake, repo=repo, pid=cfg["id"], bot=bot)


def _msg(chat_id, text, kind="private"):
    return {"message": {"chat": {"id": chat_id, "type": kind}, "text": text}}


def test_start_and_stop_manage_subscribers(tg):
    tg.bot.handle_update(_msg(11, "/start"))
    tg.bot.handle_update(_msg(11, "/start"))                          # pressing Start twice does not duplicate
    tg.bot.handle_update(_msg(22, "/start@ecotech_bot"))
    assert tg.repo.list_subscribers(tg.pid) == [11, 22]
    assert "підписані" in tg.fake.texts(11)[0] and "вже підписані" in tg.fake.texts(11)[1]
    tg.bot.handle_update(_msg(11, "/stop"))
    assert tg.repo.list_subscribers(tg.pid) == [22]                  # the id is deleted, not just flagged
    tg.bot.handle_update(_msg(33, "привіт"))                           # anything else: help, no subscription
    assert tg.repo.list_subscribers(tg.pid) == [22] and "/start" in tg.fake.texts(33)[0]
    tg.bot.handle_update(_msg(-100, "/start", kind="group"))          # groups and channels are ignored
    assert tg.repo.list_subscribers(tg.pid) == [22]


def test_webhook_checks_secret(tg, monkeypatch):
    from app import api
    monkeypatch.setattr(api, "bot", tg.bot)
    c = TestClient(api.app)
    hdr = {"X-Telegram-Bot-Api-Secret-Token": tg.bot.secret()}
    assert c.post("/telegram/webhook", json=_msg(5, "/start")).status_code == 403
    assert c.post("/telegram/webhook", json=_msg(5, "/start"), headers={"X-Telegram-Bot-Api-Secret-Token": "x"}).status_code == 403
    assert tg.repo.list_subscribers(tg.pid) == []
    assert c.post("/telegram/webhook", json=_msg(5, "/start"), headers=hdr).json() == {"ok": True}
    assert tg.repo.list_subscribers(tg.pid) == [5]
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")                            # bot not configured -> endpoint does not exist
    assert c.post("/telegram/webhook", json=_msg(5, "/start"), headers=hdr).status_code == 404


def test_notify_preview_and_broadcast(tg):
    h = {"X-Admin": "1"}
    for chat in (11, 22, 33):
        tg.repo.add_subscriber(tg.pid, chat)
    tg.fake.fail[22] = {"code": 403}                                    # 22 blocked the bot
    tg.fake.fail[33] = {"code": 500}                                    # a temporary Telegram error
    assert tg.client.get("/api/admin/notify/preview?key=2026-09").status_code == 401
    p = tg.client.get("/api/admin/notify/preview?key=2026-09", auth=AUTH).json()
    assert p["enabled"] and p["subscribers"] == 3 and "Нараховано інвесторам" in p["text"] and tg.fake.calls == []
    assert tg.client.post("/api/admin/notify", json={"key": "2026-09"}, headers=h).status_code == 401
    r = tg.client.post("/api/admin/notify", json={"key": "2026-09"}, headers=h, auth=AUTH)
    assert r.json() == {"sent": 1, "failed": 1, "removed": 1}
    assert tg.fake.texts(11) == [p["text"]]
    assert tg.repo.list_subscribers(tg.pid) == [11, 33]                 # the blocker is dropped, the other is kept
    assert tg.repo.audit_tail(tg.pid)[0]["action"] == "notify"


def test_broadcast_retries_once_after_rate_limit(tg):
    tg.repo.add_subscriber(tg.pid, 11)
    pauses = []
    bot = Bot(tg.repo, tg.pid, call=tg.fake, sleep=pauses.append)
    tg.fake.fail[11] = {"code": 429, "retry_after": 2}
    assert bot.broadcast("x") == {"sent": 0, "failed": 1, "removed": 0}
    assert 2 in pauses and tg.fake.texts(11) == ["x", "x"]              # waited as told, tried twice, then gave up


def test_notify_disabled_and_unknown_report(tg, monkeypatch):
    h = {"X-Admin": "1"}
    assert tg.client.get("/api/admin/notify/preview?key=nope", auth=AUTH).status_code == 404
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN")
    r = tg.client.post("/api/admin/notify", json={"key": "2026-09"}, headers=h, auth=AUTH)
    assert r.status_code == 503 and tg.fake.calls == []


def test_webhook_setup_and_status(tg, monkeypatch):
    h = {"X-Admin": "1"}
    assert tg.client.post("/api/admin/telegram/webhook", headers=h, auth=AUTH).json() == {
        "webhook_url": "https://example.org/telegram/webhook"}
    method, payload = [c for c in tg.fake.calls if c[0] == "setWebhook"][0]
    assert payload["secret_token"] == tg.bot.secret() and payload["allowed_updates"] == ["message"]
    st = tg.client.get("/api/admin/telegram/status", auth=AUTH).json()
    assert st["enabled"] and st["subscribers"] == 0 and st["webhook_ok"] is False     # the fake reports no webhook url
    monkeypatch.setenv("PUBLIC_URL", "http://insecure.example")
    assert tg.client.post("/api/admin/telegram/webhook", headers=h, auth=AUTH).status_code == 502   # https is required


def test_month_message_from_chat_data(cfg):
    from app.notify import build_month_message
    repo = Repo(":memory:")
    load_seed(repo, cfg["id"], ROOT / "data" / "seed" / "eti1.yaml")
    m = repo.get_row("monthly", cfg["id"], "2026-10-01")
    dash = {"kpi": {"next_payout": {"label": "Q4 2026", "uah": 100000, "low_uah": 90000, "high_uah": 110000,
                                    "pay_date": "2027-01-25"}}}
    msg = build_month_message(m, cfg, "https://example.org", dash)
    assert msg.startswith("📈 Додано дані за жовтень 2026") and "попередні дані" in msg and "31" in msg
    assert "Q4 2026" in msg and "100 000 грн" in msg and "90 000 грн – 110 000 грн" in msg and "25.01.2027" in msg
    assert "Остаточні цифри" in msg and msg.endswith("https://example.org")
    done = build_month_message({**m, "status": "reconciled"}, cfg)                  # no dashboard, reconciled month
    assert "після фінальної звірки" in done and "Остаточні цифри" not in done and "Прогноз" not in done


def test_final_report_message_mentions_locked_quarter_and_forecast(cfg):
    repo = Repo(":memory:")
    load_seed(repo, cfg["id"], ROOT / "data" / "seed" / "eti1.yaml")
    r = repo.get_row("report", cfg["id"], "2026-09")
    dash = {"quarters": [{"label": "Q3 2026", "status": "locked", "report_keys": ["2026-07-08", "2026-09"]}],
            "kpi": {"next_payout": {"label": "Q4 2026", "uah": 100000, "pay_date": "2027-01-25"}}}
    msg = build_message(r, cfg, tiers_from_config(cfg["tiers"]), "", dash)
    assert "Квартал Q3 2026 зафіксовано" in msg and "Прогноз наступної виплати (Q4 2026)" in msg


def test_notify_month_scenario_via_admin(tg):
    h = {"X-Admin": "1"}
    tg.repo.add_subscriber(tg.pid, 11)
    p = tg.client.get("/api/admin/notify/preview?kind=month&key=2026-10-01", auth=AUTH).json()
    assert p["text"].startswith("📈 Додано дані за жовтень 2026") and p["subscribers"] == 1
    assert tg.client.get("/api/admin/notify/preview?kind=month&key=2030-01-01", auth=AUTH).status_code == 404
    assert tg.client.get("/api/admin/notify/preview?kind=other&key=2026-09", auth=AUTH).status_code == 422
    r = tg.client.post("/api/admin/notify", json={"kind": "month", "key": "2026-10-01"}, headers=h, auth=AUTH)
    assert r.json() == {"sent": 1, "failed": 0, "removed": 0} and tg.fake.texts(11) == [p["text"]]
    assert tg.repo.audit_tail(tg.pid)[0]["entity"] == "monthly"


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


def test_telegram_button_only_when_bot_is_configured(site, monkeypatch):
    for k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_BOT_USERNAME"):
        monkeypatch.delenv(k, raising=False)
    assert "Сповіщати про нові звіти" not in site.get("/").text
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", "ecotech_bot")                       # username alone is not enough
    assert "Сповіщати про нові звіти" not in site.get("/").text
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    assert 'href="https://t.me/ecotech_bot?start=site"' in site.get("/").text
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", '"><script>')
    assert "t.me/" not in site.get("/").text                                         # a malformed username is ignored


# ---- static content pages / AdSense tag ----
def test_content_pages_and_sitemap(site):
    client = site
    for path, word in (("/about", "Паспорт проєкту"), ("/how-it-works", "Методика"), ("/faq", "Словник термінів"),
                       ("/privacy", "Політика")):
        r = client.get(path)
        assert r.status_code == 200 and word in r.text
        assert 'href="/about"' in r.text and 'href="/faq"' in r.text      # navigation on every page
        assert '<meta name="description"' in r.text
    assert "Про дашборд" in client.get("/").text
    sm = client.get("/sitemap.xml")
    assert sm.status_code == 200 and "/how-it-works" in sm.text
    assert "12%" in client.get("/how-it-works").text                       # tiers come from the config


def test_static_adsense_tag_in_google_mode(site, monkeypatch):
    client = site
    monkeypatch.setenv("ADSENSE_CLIENT", "ca-pub-1234567890123456")
    monkeypatch.setenv("CONSENT_MODE", "google")
    head = client.get("/about").text.split("</head>")[0]
    assert 'adsbygoogle.js?client=ca-pub-1234567890123456" crossorigin="anonymous"' in head
    assert head.index("consent','default'") < head.index("adsbygoogle.js")   # consent defaults go first
    monkeypatch.setenv("CONSENT_MODE", "")
    assert "adsbygoogle.js" not in client.get("/about").text.split("</head>")[0]


def test_faq_mentions_telegram_and_support(site, monkeypatch):
    t = site.get("/faq").text
    assert "Сповіщати про нові звіти" in t and "Підтримати автора" in t and "/stop" in t
    assert "Функція готується" in t                      # bot not configured -> no live button yet
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_BOT_USERNAME", "ecotech_bot")
    assert "Функція готується" not in site.get("/faq").text
