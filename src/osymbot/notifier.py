"""Telegram Bot API (kütüphanesiz) + mesaj şablonları."""

from __future__ import annotations

import html
import logging
import re
import time

import httpx

from .decide import Decision

log = logging.getLogger(__name__)

API = "https://api.telegram.org"
MAX_LEN = 4096
MIN_INTERVAL = 1.1
MAX_ATTEMPTS = 3
UNKNOWN_HINT = "❓ Sınıflandırılamadı. Yeni bir sınav olabilir; config/exams.yaml'a ekleyebilirsin."


class TelegramError(Exception):
    """Kalıcı Telegram hatası (yanlış token, chat bulunamadı, 3 denemede başarısız…)."""


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def mask_token(text: str, token: str) -> str:
    return text.replace(token, "***") if token else text


_TOKEN_IN_TEXT = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


class RedactingFormatter(logging.Formatter):
    """Son log metnindeki (traceback dahil) token'ları maskeler; panelden sonradan girilenler dahil."""

    def __init__(self, fmt: str, secret: str = ""):
        super().__init__(fmt)
        self.secret = secret

    def format(self, record: logging.LogRecord) -> str:
        return _TOKEN_IN_TEXT.sub("***", mask_token(super().format(record), self.secret))


class Telegram:
    def __init__(self, token: str, client: httpx.Client | None = None,
                 sleep=time.sleep, monotonic=time.monotonic):
        self.token = token
        self.client = client or httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0))
        self._sleep = sleep
        self._monotonic = monotonic
        self._last: float | None = None

    def _url(self, method: str) -> str:
        return f"{API}/bot{self.token}/{method}"

    def _call(self, method: str, payload: dict) -> dict:
        last_err = "bilinmeyen hata"
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if self._last is not None:
                wait = MIN_INTERVAL - (self._monotonic() - self._last)
                if wait > 0:
                    self._sleep(wait)
            self._last = self._monotonic()
            try:
                resp = self.client.post(self._url(method), json=payload)
            except httpx.HTTPError as exc:
                last_err = mask_token(f"{type(exc).__name__}: {exc}", self.token)
                log.warning("Telegram %s ağ hatası (deneme %d/%d): %s", method, attempt, MAX_ATTEMPTS, last_err)
                self._sleep(2 ** attempt)
                continue
            try:
                body = resp.json()
            except ValueError:
                body = {}
            if resp.status_code == 429:
                retry_after = int((body.get("parameters") or {}).get("retry_after", 5))
                last_err = f"HTTP 429 (retry_after={retry_after})"
                log.warning("Telegram hız sınırı, %ds bekleniyor (deneme %d/%d)", retry_after, attempt, MAX_ATTEMPTS)
                self._sleep(retry_after)
                continue
            if resp.status_code >= 500:
                last_err = f"HTTP {resp.status_code}"
                log.warning("Telegram %s sunucu hatası %s (deneme %d/%d)", method, resp.status_code, attempt, MAX_ATTEMPTS)
                self._sleep(2 ** attempt)
                continue
            if resp.status_code != 200 or not body.get("ok"):
                desc = mask_token(str(body.get("description", resp.text[:200])), self.token)
                raise TelegramError(f"{method}: HTTP {resp.status_code}: {desc}")
            return body
        raise TelegramError(f"{method}: {MAX_ATTEMPTS} denemede başarısız: {last_err}")

    def send(self, chat_id: str, text: str) -> None:
        if len(text) > MAX_LEN:
            text = text[: MAX_LEN - 1] + "…"
        self._call("sendMessage", {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        })

    def get_updates(self) -> list[dict]:
        return self._call("getUpdates", {"limit": 100}).get("result", [])

    def get_me(self) -> dict:
        return self._call("getMe", {}).get("result", {})

    def get_webhook_url(self) -> str:
        return self._call("getWebhookInfo", {}).get("result", {}).get("url", "")

    def close(self) -> None:
        self.client.close()


def discover_chats(updates: list[dict]) -> dict[str, str]:
    """getUpdates sonucundan {chat_id: görünen ad}."""
    chats: dict[str, str] = {}
    for u in updates:
        msg = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        chat = msg.get("chat") or {}
        if "id" in chat:
            name = chat.get("title") or " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")])) \
                or chat.get("username") or "?"
            chats[str(chat["id"])] = name
    return chats


# ---- şablonlar --------------------------------------------------------------

def format_single(d: Decision, summary: str | None = None) -> str:
    ann = d.ann
    lines = [
        f"{d.event.emoji} <b>{esc(d.tag)}</b> — {esc(d.event.label)}",
        esc(ann.title),
    ]
    if summary:
        lines.append(f"<i>{esc(summary)}</i>")
    lines.append(f"📅 {ann.published:%d.%m.%Y}" if ann.published else f"📅 {esc(ann.raw_date_text or '?')}")
    lines.append(f"🔗 {esc(ann.url)}")
    if d.unknown:
        lines.append(UNKNOWN_HINT)
    text = "\n".join(lines)
    if len(text) > MAX_LEN:
        text = text[: MAX_LEN - 1] + "…"
    return text


def _short(s: str, n: int = 150) -> str:
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _digest_line(i: int, d: Decision) -> str:
    return f"{i}) {d.event.emoji} <b>{esc(d.tag)}</b> — {esc(_short(d.ann.title))}\n   {esc(d.ann.url)}"


def digest_chunks(decisions: list[Decision], max_items: int,
                  title: str = "yeni ÖSYM duyurusu") -> list[tuple[list[int], str]]:
    """Çoklu duyuru özeti; her mesaj ≤ max_items kayıt ve ≤ 4096 karakter.

    Döner: [(mesajdaki kayıtların indeksleri, mesaj metni), ...]
    """
    n = len(decisions)
    header_reserve = 64
    chunks: list[list[tuple[int, str]]] = [[]]
    size = 0
    for i, d in enumerate(decisions):
        line = _digest_line(i + 1, d)
        if chunks[-1] and (len(chunks[-1]) >= max_items or size + len(line) + 1 > MAX_LEN - header_reserve):
            chunks.append([])
            size = 0
        chunks[-1].append((i, line))
        size += len(line) + 1
    any_unknown = any(d.unknown for d in decisions)
    out = []
    for idx, rows in enumerate(chunks, 1):
        part = f" ({idx}/{len(chunks)})" if len(chunks) > 1 else ""
        body = f"📬 <b>{n} {esc(title)}</b>{part}\n" + "\n".join(line for _, line in rows)
        if any_unknown and idx == len(chunks) and len(body) + len(UNKNOWN_HINT) + 1 <= MAX_LEN:
            body += "\n" + UNKNOWN_HINT
        out.append(([i for i, _ in rows], body))
    return out


def format_digest(decisions: list[Decision], max_items: int, title: str = "yeni ÖSYM duyurusu") -> list[str]:
    return [text for _, text in digest_chunks(decisions, max_items, title)]
