"""Texts of the Telegram messages (sent by `bot.Bot.broadcast`). Two scenarios:
  * a final report of the company (a quarter or several months)  -> `build_message`
  * a month added from the company's chat message (preliminary)   -> `build_month_message`
`dash` is the dashboard dict (`build_dashboard`) and is optional: it adds the forecast of the next payout."""
from __future__ import annotations

from datetime import date, timedelta

from .waterfall import split_base


def _uah(v: float) -> str:
    return f"{v:,.0f}".replace(",", " ") + " грн"


def _pct(v: float) -> str:
    return f"{v * 100:.1f}".replace(".", ",") + "%"


def _dt(d: date) -> str:
    return d.strftime("%d.%m.%Y")


MONTHS = ["січень", "лютий", "березень", "квітень", "травень", "червень", "липень", "серпень", "вересень", "жовтень",
          "листопад", "грудень"]


def _forecast_line(dash: dict | None, ref: dict) -> str | None:
    n = ((dash or {}).get("kpi") or {}).get("next_payout")
    if not n or n.get("uah") is None:
        return None
    rng = (f" (діапазон {_uah(n['low_uah'])} – {_uah(n['high_uah'])})"
           if n.get("low_uah") is not None and n.get("high_uah") is not None else "")
    when = f", орієнтовно {_dt(date.fromisoformat(n['pay_date']))}" if n.get("pay_date") else ""
    return (f"Прогноз наступної виплати ({n['label']}) для частки ${ref['invested_usd']:,.0f}".replace(",", " ")
            + f": ≈ {_uah(n['uah'])}{rng}{when}")


def build_message(r: dict, cfg: dict, tiers: list[tuple[float, float]], public_url: str = "",
                  dash: dict | None = None) -> str:
    """Scenario 2: a final report of the company (DB dict)."""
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
        f"📊 Фінальний звіт кооперативу «{cfg.get('name', 'Екотек Інвест')}»",
        f"Період: {_dt(start)} – {_dt(end)} ({r['days']} дн.)",
        f"База для виплат: {_uah(r['base'])}",
        f"Нараховано інвесторам: {_uah(pool)}" + (f" (з них борг УкрЕнерго {_uah(debt)})" if debt else ""),
        f"Дохідність проєкту: {_pct(proj_yield)} річних, інвестора: {_pct(inv_yield)} річних",
        f"Для частки ${ref['invested_usd']:,.0f}".replace(",", " ")
        + f": ≈ {_uah(mine)}" + (f", у т.ч. борг ≈ {_uah(mine_debt)}" if debt else ""),
        (f"Дата виплати: {_dt(pay)}" if r.get("pay_date") else f"Орієнтовна дата виплати: {_dt(pay)}"),
    ]
    locked = next((q for q in (dash or {}).get("quarters", [])
                   if q.get("status") == "locked" and r["key"] in (q.get("report_keys") or [])), None)
    if locked:
        lines.append(f"Квартал {locked['label']} зафіксовано: фактичні дані замінили прогноз.")
    fc = _forecast_line(dash, ref)
    if fc and not (locked and (dash["kpi"]["next_payout"] or {}).get("label") == locked["label"]):
        lines.append(fc)
    if public_url:
        lines.append(f"Деталі й розрахунок для вашої суми: {public_url}")
    return "\n".join(lines)


def build_month_message(m: dict, cfg: dict, public_url: str = "", dash: dict | None = None) -> str:
    """Scenario 1: a month added from the company's chat message (DB monthly row)."""
    d = date.fromisoformat(m["month"])
    ref = cfg["reference_investor"]
    reconciled = m.get("status") == "reconciled"
    lines = [
        f"📈 Додано дані за {MONTHS[d.month - 1]} {d.year}",
        "Джерело: повідомлення компанії в чаті інвесторів, "
        + ("дані після фінальної звірки." if reconciled else "попередні дані, ще без остаточної звірки."),
        f"Робочих днів: {m['days']}" + (f", циклів: {m['cycles']:.1f}".replace(".", ",") if m.get("cycles") else ""),
        f"Дохід за вирахуванням вартості електроенергії: {_uah(m['net_uah'])}",
    ]
    fc = _forecast_line(dash, ref)
    if fc:
        lines.append(fc)
    if not reconciled:
        lines.append("Остаточні цифри будуть у фінальному звіті кооперативу, прогноз тоді буде уточнено.")
    if public_url:
        lines.append(f"Деталі й розрахунок для вашої суми: {public_url}")
    return "\n".join(lines)
