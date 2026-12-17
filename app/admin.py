"""Admin side: add / edit reports, monthly figures and UkrEnergo debt repayments.

Protected by a login form: the password is ADMIN_PASSWORD (the admin side is disabled when it is not set)
and a successful login sets a signed, HttpOnly, SameSite=Strict session cookie (12 hours; changing the
password invalidates every session). HTTP Basic credentials are still accepted for scripts, but the server
never sends a `WWW-Authenticate` challenge, so the browser shows no login dialog of its own.
Every change is written to the audit log. Mutating calls need the `X-Admin: 1` header as well.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re
import secrets
import time
from datetime import date, datetime, timezone
from urllib.parse import parse_qs
from pathlib import Path
from typing import Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field, model_validator

from .ingest import MAX_IMAGE_BYTES, extract_report_from_image, parse_chat, report_key
from .bot import Bot, TelegramError
from .notify import build_message, build_month_message
from .model import Report, check_reports, month_overlaps
from .waterfall import tiers_from_config

STATIC = Path(__file__).resolve().parent / "static"


class ReportIn(BaseModel):
    key: str | None = Field(None, max_length=40, pattern=r"^[0-9A-Za-z_\-]+$")
    period_start: date
    period_end: date
    days: int = Field(gt=0, le=400)
    cycles: float | None = Field(None, ge=0, le=100000)
    revenue: float = Field(ge=0)
    prior_tax: float = Field(0, ge=0)
    opex_electricity: float = Field(ge=0)
    opex_personnel: float = Field(ge=0)
    opex_software: float = Field(ge=0)
    profit_tax: float = Field(0, ge=0)
    base: float
    pool: float = Field(ge=0)
    debt_pool: float = Field(0, ge=0)
    mgmt: float = Field(ge=0)
    nbu_rate: float = Field(gt=0, lt=1000)
    pay_date: date | None = None
    reported_yield: float | None = Field(None, ge=0, le=20)           # fractions, 0.343 = 34.3%
    reported_investor_yield: float | None = Field(None, ge=0, le=20)
    note: str = Field("", max_length=500)

    @model_validator(mode="after")
    def _consistent(self):
        if self.period_end < self.period_start:
            raise ValueError("Кінець періоду раніше за початок")
        if self.debt_pool > self.pool:
            raise ValueError("Борг УкрЕнерго більший за суму до виплати інвесторам")
        return self


class NotifyIn(BaseModel):
    kind: Literal["report", "month"] = "report"
    key: str = Field(max_length=40, pattern=r"^[0-9A-Za-z_\-]+$")


class MonthlyIn(BaseModel):
    month: date
    days: int = Field(gt=0, le=31)
    cycles: float | None = Field(None, ge=0, le=1000)
    net_uah: float = Field(gt=0)
    status: Literal["preliminary", "reconciled"] = "preliminary"
    note: str = Field("", max_length=500)


class RepaymentIn(BaseModel):
    day: date
    pool_uah: float = Field(gt=0)
    note: str = Field("", max_length=500)


class ChatIn(BaseModel):
    text: str = Field(min_length=1, max_length=30000)


class ImageIn(BaseModel):
    filename: str = Field(max_length=200)
    media_type: str
    data_base64: str


def make_router(repo, cfg: dict, upload_dir: Path,
                get_password: Callable[[], str | None] = lambda: os.environ.get("ADMIN_PASSWORD"),
                get_api_key: Callable[[], str | None] = lambda: os.environ.get("ANTHROPIC_API_KEY"),
                client_factory: Callable[[], object] | None = None,
                bot: Bot | None = None,
                dashboard: Callable[[], dict] | None = None) -> APIRouter:
    pid = cfg["id"]
    bot = bot or Bot(repo, pid)
    capital = float(cfg["capital_usd"])
    tiers = tiers_from_config(cfg["tiers"])
    basic = HTTPBasic(auto_error=False)
    router = APIRouter()

    COOKIE, TTL = "eti_admin", 12 * 3600
    fails: dict[str, list[float]] = {}                         # client ip -> times of failed logins

    def _key(password: str) -> bytes:
        return hashlib.sha256(("ecotech-admin-session:" + password).encode()).digest()

    def _token(password: str) -> str:
        exp = str(int(time.time()) + TTL)
        return exp + "." + hmac.new(_key(password), exp.encode(), "sha256").hexdigest()

    def _session_ok(request: Request, password: str) -> bool:
        exp, _, sig = (request.cookies.get(COOKIE) or "").partition(".")
        good = hmac.new(_key(password), exp.encode(), "sha256").hexdigest()
        return exp.isdigit() and int(exp) > time.time() and secrets.compare_digest(sig.encode(), good.encode())

    def _basic_ok(creds: HTTPBasicCredentials | None, password: str) -> bool:
        return (creds is not None and secrets.compare_digest(creds.username.encode(), b"admin")
                and secrets.compare_digest(creds.password.encode(), password.encode()))

    def _is_authed(request: Request, creds: HTTPBasicCredentials | None, password: str) -> bool:
        return _session_ok(request, password) or _basic_ok(creds, password)

    def auth(request: Request, creds: HTTPBasicCredentials | None = Depends(basic)) -> None:
        password = get_password()
        if not password:
            raise HTTPException(503, "Адмінку вимкнено: на сервері не задано ADMIN_PASSWORD")
        if not _is_authed(request, creds, password):
            if creds is not None:
                time.sleep(0.5)                               # slows down password guessing
            raise HTTPException(401, "Потрібен вхід")         # no WWW-Authenticate: the page shows its own form
        if request.method not in ("GET", "HEAD") and request.headers.get("x-admin") != "1":
            raise HTTPException(403, "Відсутній заголовок X-Admin")

    guard = [Depends(auth)]

    def _row(model: BaseModel) -> dict:
        return model.model_dump(mode="json")

    def _report_obj(r: dict) -> Report:
        d = {k: v for k, v in r.items() if k not in ("kind", "source")}     # DB rows carry both
        d.update(period_start=date.fromisoformat(r["period_start"]), period_end=date.fromisoformat(r["period_end"]),
                 pay_date=date.fromisoformat(r["pay_date"]) if r.get("pay_date") else None)
        return Report(kind="final", **d)

    def _checks(r: dict) -> list[dict]:
        return check_reports([_report_obj(r)], capital, tiers)

    def _overlaps(r: dict, key: str) -> list[str]:
        months = {m for m, _ in month_overlaps(date.fromisoformat(r["period_start"]),
                                               date.fromisoformat(r["period_end"]))}
        return [o["key"] for o in repo.list_rows("report", pid) if o["key"] != key and months & {
            m for m, _ in month_overlaps(date.fromisoformat(o["period_start"]), date.fromisoformat(o["period_end"]))}]

    # --- page and data ------------------------------------------------------------------------
    NO_STORE = {"Cache-Control": "no-store"}

    @router.get("/admin", include_in_schema=False)
    def admin_page(request: Request, creds: HTTPBasicCredentials | None = Depends(basic)):
        password = get_password()
        if not password:
            raise HTTPException(503, "Адмінку вимкнено: на сервері не задано ADMIN_PASSWORD")
        page = "admin.html" if _is_authed(request, creds, password) else "login.html"
        return FileResponse(STATIC / page, headers=NO_STORE)

    @router.post("/admin/login", include_in_schema=False)
    async def admin_login(request: Request):
        password = get_password()
        if not password:
            raise HTTPException(503, "Адмінку вимкнено: на сервері не задано ADMIN_PASSWORD")
        ip, now = (request.client.host if request.client else "?"), time.time()
        recent = [t for t in fails.get(ip, []) if now - t < 600]
        if len(recent) >= 8:                                   # too many wrong passwords: wait 10 minutes
            return RedirectResponse("/admin?e=2", status_code=303)
        form = parse_qs((await request.body()).decode("utf-8", "ignore"))
        given = (form.get("password") or [""])[0]
        if not secrets.compare_digest(given.encode(), password.encode()):
            fails[ip] = recent + [now]
            time.sleep(0.5)
            return RedirectResponse("/admin?e=1", status_code=303)
        fails.pop(ip, None)
        resp = RedirectResponse("/admin", status_code=303)
        resp.set_cookie(COOKIE, _token(password), max_age=TTL, httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", path="/")
        return resp

    @router.post("/admin/logout", include_in_schema=False)
    def admin_logout():
        resp = RedirectResponse("/admin", status_code=303)
        resp.delete_cookie(COOKIE, path="/")
        return resp

    @router.get("/api/admin/data", dependencies=guard)
    def data():
        reports = repo.list_rows("report", pid)
        return {"reports": reports, "monthly": repo.list_rows("monthly", pid),
                "repayments": repo.list_rows("repayment", pid), "audit": repo.audit_tail(pid),
                "checks": {r["key"]: _checks(r) for r in reports},
                "claude_enabled": bool(get_api_key()), "telegram_enabled": bot.enabled()}

    # --- final reports ----------------------------------------------------------------------------
    @router.post("/api/admin/report/check", dependencies=guard)
    def report_check(body: ReportIn):
        r = _row(body)
        key = body.key or report_key(body.period_start, body.period_end)
        return {"key": key, "checks": _checks(r), "overlaps": _overlaps(r, key)}

    @router.post("/api/admin/report", dependencies=guard)
    def report_save(body: ReportIn):
        r = _row(body)
        r["kind"] = "final"
        r["key"] = key = body.key or report_key(body.period_start, body.period_end)
        clash = _overlaps(r, key)
        if clash:
            raise HTTPException(409, f"Період перетинається зі звітом {', '.join(clash)}: місяці були б пораховані двічі")
        before = repo.get_row("report", pid, key)
        repo.put_row("report", pid, r, "admin")
        repo.audit("update" if before else "create", "report", pid, key, before, repo.get_row("report", pid, key))
        return {"key": key, "created": before is None, "checks": _checks(r)}

    @router.delete("/api/admin/report/{key}", dependencies=guard)
    def report_delete(key: str):
        before = repo.get_row("report", pid, key)
        if before is None:
            raise HTTPException(404, "Звіт не знайдено")
        repo.delete_row("report", pid, key)
        repo.audit("delete", "report", pid, key, before, None)
        return {"deleted": key}

    # --- monthly figures --------------------------------------------------------------------------
    @router.post("/api/admin/monthly", dependencies=guard)
    def monthly_save(body: list[MonthlyIn]):
        saved = []
        for item in body:
            row = _row(item)
            row["month"] = item.month.replace(day=1).isoformat()
            before = repo.get_row("monthly", pid, row["month"])
            repo.put_row("monthly", pid, row, "admin")
            repo.audit("update" if before else "create", "monthly", pid, row["month"], before,
                       repo.get_row("monthly", pid, row["month"]))
            saved.append(row["month"])
        return {"saved": saved}

    @router.delete("/api/admin/monthly/{month}", dependencies=guard)
    def monthly_delete(month: str):
        before = repo.get_row("monthly", pid, month)
        if before is None:
            raise HTTPException(404, "Місяць не знайдено")
        repo.delete_row("monthly", pid, month)
        repo.audit("delete", "monthly", pid, month, before, None)
        return {"deleted": month}

    # --- UkrEnergo debt repayments -----------------------------------------------------------------
    @router.post("/api/admin/repayment", dependencies=guard)
    def repayment_save(body: RepaymentIn):
        row = _row(body)
        before = repo.get_row("repayment", pid, row["day"])
        repo.put_row("repayment", pid, row, "admin")
        repo.audit("update" if before else "create", "repayment", pid, row["day"], before,
                   repo.get_row("repayment", pid, row["day"]))
        return {"saved": row["day"]}

    @router.delete("/api/admin/repayment/{day}", dependencies=guard)
    def repayment_delete(day: str):
        before = repo.get_row("repayment", pid, day)
        if before is None:
            raise HTTPException(404, "Погашення не знайдено")
        repo.delete_row("repayment", pid, day)
        repo.audit("delete", "repayment", pid, day, before, None)
        return {"deleted": day}

    # --- Telegram channel notification ---------------------------------------------------------------
    def _dash() -> dict | None:
        try:
            return dashboard() if dashboard else None
        except Exception:                       # the forecast line is a bonus: no rates / no network must not block the post
            return None

    def _message(kind: str, key: str) -> str:
        url = os.environ.get("PUBLIC_URL", "").strip()
        if kind == "month":
            m = repo.get_row("monthly", pid, key)
            if m is None:
                raise HTTPException(404, "Місяць не знайдено")
            return build_month_message(m, cfg, url, _dash())
        r = repo.get_row("report", pid, key)
        if r is None:
            raise HTTPException(404, "Звіт не знайдено")
        return build_message(r, cfg, tiers, url, _dash())

    @router.get("/api/admin/notify/preview", dependencies=guard)
    def notify_preview(key: str, kind: Literal["report", "month"] = "report"):
        return {"text": _message(kind, key), "enabled": bot.enabled(), "subscribers": repo.count_subscribers(pid)}

    @router.post("/api/admin/notify", dependencies=guard)
    def notify_send(body: NotifyIn):
        if not bot.enabled():
            raise HTTPException(503, "Бот вимкнено: не задано TELEGRAM_BOT_TOKEN")
        text = _message(body.kind, body.key)
        result = bot.broadcast(text)
        repo.audit("notify", "report" if body.kind == "report" else "monthly", pid, body.key, None, {"telegram": result})
        return result

    @router.get("/api/admin/telegram/status", dependencies=guard)
    def telegram_status():
        return bot.status()

    @router.post("/api/admin/telegram/webhook", dependencies=guard)
    def telegram_webhook_setup():
        if not bot.enabled():
            raise HTTPException(503, "Бот вимкнено: не задано TELEGRAM_BOT_TOKEN")
        try:
            return bot.set_webhook()
        except TelegramError as exc:
            raise HTTPException(502, str(exc)) from exc

    # --- helpers that read the company's reports ---------------------------------------------------
    @router.post("/api/admin/parse-chat", dependencies=guard)
    def chat_parse(body: ChatIn):
        rows, problems = parse_chat(body.text)
        return {"rows": rows, "problems": problems}

    @router.post("/api/admin/parse-image", dependencies=guard)
    def image_parse(body: ImageIn):
        if not get_api_key():
            raise HTTPException(503, "Розпізнавання вимкнено: на сервері не задано ANTHROPIC_API_KEY")
        try:
            data = base64.b64decode(body.data_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, "Некоректні дані зображення")
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Зображення більше 5 МБ")
        client = client_factory() if client_factory else None
        try:
            result = extract_report_from_image(data, body.media_type, client=client)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        except Exception as exc:                              # network / API errors from the SDK
            raise HTTPException(502, f"Помилка Claude API: {type(exc).__name__}")
        # keep the original picture next to the database: the audit trail for what was typed in
        upload_dir.mkdir(parents=True, exist_ok=True)
        safe = re.sub(r"[^0-9A-Za-z._-]", "_", body.filename)[:80] or "report"
        saved = upload_dir / f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{safe}"
        saved.write_bytes(data)
        result["saved_as"] = saved.name
        return result

    return router
