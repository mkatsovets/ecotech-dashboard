"""Telegram bot: people press Start to subscribe, the operator broadcasts a message about a new report.

Telegram calls our webhook (`/telegram/webhook`) when somebody writes to the bot. We keep only the numeric
chat id of the subscriber (nothing else) and delete it on /stop or when the user blocks the bot.
Env: TELEGRAM_BOT_TOKEN, TELEGRAM_BOT_USERNAME (without @), PUBLIC_URL (webhook address and links).
Everything is off while TELEGRAM_BOT_TOKEN is empty.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import urllib.error
import urllib.request
from typing import Callable

API = "https://api.telegram.org/bot{token}/{method}"


class TelegramError(RuntimeError):
    def __init__(self, message: str, code: int = 0, retry_after: int = 0):
        super().__init__(message)
        self.code, self.retry_after = code, retry_after


def call_api(token: str, method: str, payload: dict) -> dict:
    """POST to the Bot API; returns the `result`. Raises TelegramError with a readable reason."""
    req = urllib.request.Request(API.format(token=token, method=method), method="POST",
                                 data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            body = json.load(exc)
        except Exception:
            body = {}
        raise TelegramError(f"Telegram відхилив запит ({exc.code}): {body.get('description', '')}", exc.code,
                            int((body.get("parameters") or {}).get("retry_after", 0))) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise TelegramError("Не вдалося зв'язатися з Telegram") from exc
    if not body.get("ok"):
        raise TelegramError("Telegram не підтвердив запит: " + str(body.get("description", "")))
    return body.get("result")


class Bot:
    def __init__(self, repo, project_id: str, call: Callable[[str, str, dict], dict] = call_api,
                 sleep: Callable[[float], None] = time.sleep):
        self.repo, self.pid, self._call, self._sleep = repo, project_id, call, sleep

    # --- configuration (read from the environment on every use, so a restart is enough) ------------
    @property
    def token(self) -> str:
        return os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()

    @property
    def username(self) -> str:
        return os.environ.get("TELEGRAM_BOT_USERNAME", "").strip().lstrip("@")

    @property
    def public_url(self) -> str:
        return os.environ.get("PUBLIC_URL", "").strip().rstrip("/")

    def enabled(self) -> bool:
        return bool(self.token)

    def secret(self) -> str:
        """Value Telegram echoes in a header on every webhook call (derived, so no extra variable is needed)."""
        return hashlib.sha256(("ecotech-webhook:" + self.token).encode()).hexdigest()[:32]

    def webhook_url(self) -> str:
        return self.public_url + "/telegram/webhook" if self.public_url.startswith("https://") else ""

    def api(self, method: str, payload: dict | None = None) -> dict:
        return self._call(self.token, method, payload or {})

    # --- incoming messages -------------------------------------------------------------------------
    def _say(self, chat_id: int, text: str) -> None:
        try:
            self.api("sendMessage", {"chat_id": chat_id, "text": text})
        except TelegramError:
            pass                                    # a failed reply must never break the webhook

    def handle_update(self, update: dict) -> None:
        msg = update.get("message") or {}
        chat = msg.get("chat") or {}
        if chat.get("type") != "private" or not isinstance(chat.get("id"), int):
            return
        chat_id, text = chat["id"], (msg.get("text") or "").strip()
        cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        link = f"\nДашборд: {self.public_url}" if self.public_url else ""
        if cmd == "/start":
            new = self.repo.add_subscriber(self.pid, chat_id)
            self._say(chat_id, ("Ви підписані на сповіщення «Екотек Інвест». Коли на дашборді з'явиться новий звіт, "
                                "я напишу вам. Відписатися: /stop" if new else
                                "Ви вже підписані. Відписатися: /stop") + link)
        elif cmd == "/stop":
            self.repo.remove_subscriber(self.pid, chat_id)
            self._say(chat_id, "Ви відписалися. Підписатися знову: /start")
        else:
            self._say(chat_id, "Я надсилаю сповіщення про нові звіти. /start: підписатися, /stop: відписатися." + link)

    # --- broadcast ---------------------------------------------------------------------------------
    def broadcast(self, text: str) -> dict:
        sent = failed = removed = 0
        for chat_id in self.repo.list_subscribers(self.pid):
            for attempt in (1, 2):
                try:
                    self.api("sendMessage", {"chat_id": chat_id, "text": text})
                    sent += 1
                except TelegramError as exc:
                    if exc.code in (400, 403):      # blocked the bot / chat gone: drop the subscriber
                        self.repo.remove_subscriber(self.pid, chat_id)
                        removed += 1
                    elif exc.code == 429 and attempt == 1:
                        self._sleep(min(max(exc.retry_after, 1), 30))
                        continue
                    else:
                        failed += 1
                break
            self._sleep(0.05)                       # stay far below Telegram's ~30 messages/second
        return {"sent": sent, "failed": failed, "removed": removed}

    # --- setup / status ----------------------------------------------------------------------------
    def set_webhook(self) -> dict:
        url = self.webhook_url()
        if not url:
            raise TelegramError("Задайте PUBLIC_URL з https:// (адреса сайту), щоб Telegram знав, куди надсилати")
        self.api("setWebhook", {"url": url, "secret_token": self.secret(), "allowed_updates": ["message"],
                                "drop_pending_updates": False})
        return {"webhook_url": url}

    def status(self) -> dict:
        out = {"enabled": self.enabled(), "username": self.username, "subscribers": self.repo.count_subscribers(self.pid),
               "webhook_url": "", "webhook_ok": False, "error": ""}
        if not out["enabled"]:
            return out
        try:
            info = self.api("getWebhookInfo")
            out["webhook_url"] = info.get("url", "")
            out["webhook_ok"] = bool(out["webhook_url"]) and out["webhook_url"] == self.webhook_url()
            out["error"] = info.get("last_error_message", "") or ""
        except TelegramError as exc:
            out["error"] = str(exc)
        return out
