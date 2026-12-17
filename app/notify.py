"""Text of the Telegram message about a new final report (sent by `bot.Bot.broadcast`)."""
from __future__ import annotations

from datetime import date, timedelta

from .waterfall import split_base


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
