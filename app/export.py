"""Export of the dashboard tables to XLSX (all sheets) or CSV (one table).

The tables are built from the same dict the page uses (`build_dashboard`), so the file always matches
what the investor sees. Cell = (value, kind); kind is one of: text, int, uah, usd, pct, rate, date.
"""
from __future__ import annotations

import csv
import io
from datetime import date

TABLES = {"payments": "Виплати", "quarters": "Квартали", "reports": "Звіти"}


def _d(v):
    return date.fromisoformat(v) if isinstance(v, str) and v else v


def _payments(D: dict) -> list[list]:
    head = ["Період", "Дата виплати", "Днів", "Виплата (гроші), грн", "Борг УкрЕнерго, грн", "Разом нараховано, грн",
            "Курс Приватбанку", "Виплата, $", "Річна дохідність (отримано), %", "Річна дохідність (нараховано), %"]
    rows = [[(h, "head") for h in head]]
    for p in D["payments"]:
        rows.append([(f'{p["period_start"]} – {p["period_end"]}', "text"), (_d(p["pay_date"]), "date"), (p["days"], "int"),
                     (p["cash_uah"], "uah"), (p["debt_uah"], "uah"), (p["cash_uah"] + p["debt_uah"], "uah"),
                     (p.get("rate"), "rate"), (p.get("cash_usd"), "usd"), (p.get("annual_cash"), "pct"),
                     (p.get("annual_accrued"), "pct")])
    return rows


def _quarters(D: dict) -> list[list]:
    Q = D["quarters"]
    status = {"locked": "зафіксовано", "estimate": "оцінка"}
    rows = [[("Показник, грн (без ПДВ)", "head")] + [(f'{q["label"]} ({status.get(q["status"], "прогноз")})', "head") for q in Q]]

    def line(label, fn, kind):
        rows.append([(label, "text")] + [(fn(q), kind) for q in Q])

    line("Днів", lambda q: q["days"], "int")
    line("Циклів", lambda q: q.get("cycles"), "num")
    line("Дохід кооперативу", lambda q: q["gross"], "uah")
    line("Донарахований податок за попередній період", lambda q: q["prior_tax"], "uah")
    line("Загальний дохід кооперативу", lambda q: q["gross"] + q["prior_tax"], "uah")
    line("Витрати на електроенергію", lambda q: q["elec"], "uah")
    line("Витрати на персонал", lambda q: q["personnel"], "uah")
    line("Програмне забезпечення, інтернет та РКО", lambda q: q["software"], "uah")
    line("Операційні витрати разом", lambda q: q["elec"] + q["personnel"] + q["software"], "uah")
    line("Податок на прибуток підприємств", lambda q: q["profit_tax"], "uah")
    line("База для розрахунку виплат", lambda q: q["base"], "uah")
    line("Нараховано інвесторам (пул)", lambda q: q["pool"], "uah")
    line("у т.ч. борг УкрЕнерго", lambda q: q.get("debt"), "uah")
    line("Винагорода Управляючої компанії", lambda q: q["mgmt"], "uah")
    line("Дохідність проєкту, річних, % (за методикою компанії)", lambda q: q["annual_yield"], "pct")
    line("Дохідність інвестора, річних, з боргом, % (за методикою компанії)", lambda q: q["investor_annual_yield"], "pct")
    line("Дохідність інвестора, річних, без боргу, % (за методикою компанії)", lambda q: q.get("investor_annual_yield_cash"), "pct")
    line("Ваша виплата (гроші, без боргу), грн", lambda q: q.get("cash_uah"), "uah")
    line("Ваш борг УкрЕнерго (виплата пізніше), грн", lambda q: q.get("debt_uah"), "uah")
    line("Ваша виплата разом нараховано, грн", lambda q: q.get("payout_uah"), "uah")
    line("Ваша виплата (гроші), $ — курс Приватбанку", lambda q: q.get("cash_usd"), "usd")
    line("Ваша виплата разом нараховано, $", lambda q: q.get("payout_usd"), "usd")
    line("Ваша дохідність, річних, з боргом, % (курс Приватбанку)", lambda q: q.get("annual"), "pct")
    line("Ваша дохідність, річних, без боргу, % (курс Приватбанку)", lambda q: q.get("annual_cash"), "pct")
    line("Дата виплати", lambda q: _d(q.get("pay_date")), "date")
    return rows


def _reports(D: dict) -> list[list]:
    head = ["Період", "Днів", "Цикли", "Дохід", "Донарахований податок (повернення)", "Загальний дохід", "Електроенергія",
            "Персонал", "ПЗ/інтернет/РКО", "Усього витрат", "Податок на прибуток", "База виплат", "Пул інвесторів",
            "з них борг УкрЕнерго", "Винагорода УК", "Курс НБУ", "Дохідність проєкту (звіт), %"]
    rows = [[(h, "head") for h in head]]
    for r in D["reports"]:
        rows.append([(f'{r["period_start"]} – {r["period_end"]}', "text"), (r["days"], "int"), (r.get("cycles"), "num"),
                     (r["revenue"], "uah"), (r["prior_tax"], "uah"), (r["total_income"], "uah"),
                     (r["opex_electricity"], "uah"), (r["opex_personnel"], "uah"), (r["opex_software"], "uah"),
                     (r["opex_total"], "uah"), (r["profit_tax"], "uah"), (r["base"], "uah"), (r["pool"], "uah"),
                     (r["debt_pool"], "uah"), (r["mgmt"], "uah"), (r["nbu_rate"], "rate"), (r.get("reported_yield"), "pct")])
    return rows


BUILDERS = {"payments": _payments, "quarters": _quarters, "reports": _reports}


def to_csv(D: dict, table: str) -> bytes:
    """UTF-8 with BOM and ';' so that Excel (Ukrainian locale) opens it correctly; decimal comma."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    for row in BUILDERS[table](D):
        out = []
        for v, kind in row:
            if v is None:
                out.append("")
            elif kind == "pct":
                out.append(f"{v * 100:.2f}".replace(".", ","))
            elif kind in ("uah", "usd"):
                out.append(f"{v:.2f}".replace(".", ","))
            elif kind in ("rate", "num"):
                out.append(f"{v:.4f}".rstrip("0").rstrip(".").replace(".", ","))
            elif kind == "date":
                out.append(v.strftime("%d.%m.%Y") if hasattr(v, "strftime") else str(v))
            else:
                out.append(str(v))
        w.writerow(out)
    return buf.getvalue().encode("utf-8-sig")


def to_xlsx(D: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    fmt = {"uah": "#,##0.00", "usd": "#,##0.00", "pct": "0.0%", "rate": "0.0000", "num": "0.0", "int": "0", "date": "DD.MM.YYYY"}
    wb = Workbook()
    wb.remove(wb.active)
    for key, title in TABLES.items():
        ws = wb.create_sheet(title)
        for r, row in enumerate(BUILDERS[key](D), start=1):
            for c, (v, kind) in enumerate(row, start=1):
                cell = ws.cell(row=r, column=c, value=v)
                if kind == "head":
                    cell.font = Font(bold=True)
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
                elif kind in fmt:
                    cell.number_format = fmt[kind]
        ws.freeze_panes = "B2"
        ws.column_dimensions["A"].width = 44 if key == "quarters" else 26
        for c in range(2, ws.max_column + 1):
            ws.column_dimensions[get_column_letter(c)].width = 18
    meta = wb.create_sheet("Про файл")
    for i, line in enumerate([
        "Екотек Інвест: експорт з дашборда інвестора.",
        f"Сформовано: {date.today().strftime('%d.%m.%Y')}",
        "Суми в гривнях без ПДВ. Колонки «Ваша…» залежать від вказаної суми, частки й дати початку.",
        "Квартали зі статусом «оцінка» або «прогноз» є розрахунком, а не фактом. Не є інвестиційною порадою.",
    ], start=1):
        meta.cell(row=i, column=1, value=line)
    meta.column_dimensions["A"].width = 110
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
