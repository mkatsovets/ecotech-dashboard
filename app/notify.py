"""Telegram channel notification about a new final report.

One public channel, one message per report, sent by the operator from the admin page (never
automatically). No subscriber data is stored: people subscribe in Telegram itself.
Env: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (e.g. @my_channel), PUBLIC_URL (link in the message).
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import date, timedelta

from .waterfall import split_base

API = "https://api.telegram.org/bot{token}/sendMessage"


def _uah(v: float) -> str:
    return f"{v:,.0f}".replace(",", " ") + " грн"


def _pct(v: float) -> str:
    return f"{v * 100:.1f}".replace(".", ",") + "%"


def _dt(d: date) -> str:
    return d.strftime("%d.%m.%Y")


def build_message(r: dict, cfg: dict, tiers: list[tuple[float, float]], public_url: str = "") -> str:
    """Plain-text message for one final report row (DB dict)."""
    start, end = date.fromisoformat(r["period_start"]), date.fromisoformat(r["period_end"])
    ref = cfg["reference_investor"]
    sp = split_base(r["base"], r["nbu_rate"], r["days"], float(cfg["capital_usd"]), tiers)
    pool = r["pool"]
    debt = r.get("debt_pool") or 0
    pay = (date.fromisoformat(r["pay_date"]) if r.get("pay_date")
           else end + timedelta(days=int(cfg.get("forecast", {}).get("payout_lag_days", 25))))
    inv_yield = r.get("reported_investor_yield") or sp.investor_annual_yield
    proj_yield = r.get("reported_yield") or sp.annual_yield
    mine, mine_debt = pool * ref["share"], debt * ref["share"]
    lines = [
        f"📊 Новий звіт кооперативу «{cfg.get('name', 'Екотек Інвест')}»",
        f"Період: {_dt(start)} – {_dt(end)} ({r['days']} дн.)",
        f"База для виплат: {_uah(r['base'])}",
        f"Нараховано інвесторам: {_uah(pool)}" + (f" (з них борг УкрЕнерго {_uah(debt)})" if debt else ""),
        f"Дохідність проєкту: {_pct(proj_yield)} річних, інвестора: {_pct(inv_yield)} річних",
        f"Для частки ${ref['invested_usd']:,.0f}".replace(",", " ")
        + f": ≈ {_uah(mine)}" + (f", у т.ч. борг ≈ {_uah(mine_debt)}" if debt else ""),
        f"Орієнтовна дата виплати: {_dt(pay)}",
    ]
    if public_url:
        lines.append(f"Деталі й розрахунок для вашої суми: {public_url}")
    return "\n".join(lines)


def configured() -> bool:
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() and os.environ.get("TELEGRAM_CHAT_ID", "").strip())


def send_telegram(text: str) -> None:
    """Post to the channel. Raises RuntimeError with a readable reason."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        raise RuntimeError("Не задано TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID")
    req = urllib.request.Request(API.format(token=token), method="POST",
                                 data=json.dumps({"chat_id": chat, "text": text, "disable_web_page_preview": False}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            ok = json.load(resp).get("ok")
    except urllib.error.HTTPError as exc:
        try:
            detail = json.load(exc).get("description", "")
        except Exception:
            detail = ""
        raise RuntimeError(f"Telegram відхилив запит ({exc.code}): {detail}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("Не вдалося зв'язатися з Telegram") from exc
    if not ok:
        raise RuntimeError("Telegram не підтвердив надсилання")
