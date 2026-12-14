"""Yerel web paneli (yalnızca standart kütüphane).

Parola yoktur; panel yalnızca bu bilgisayara açık yayınlanmalıdır (127.0.0.1). Tarayıcıdaki başka
sitelerin panele istek atmasına karşı: Host izin listesi (DNS rebinding), Origin eşitliği ve POST'ta
özel başlık + JSON zorunluluğu (CSRF).
"""

from __future__ import annotations

import json
import logging
import os
import signal
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from .app import EXIT_BUSY, run
from .classify import Classifier
from .config import Settings
from .notifier import Telegram, TelegramError, discover_chats
from .scheduler import Scheduler, next_slot
from .state import State
from .store import CHAT_RE, TOKEN_RE, InvalidSetting, validate_preferences
from .takvim import upcoming

log = logging.getLogger(__name__)

STATIC = Path(__file__).parent / "static"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/panel.css": ("panel.css", "text/css; charset=utf-8"),
    "/panel.js": ("panel.js", "text/javascript; charset=utf-8"),
}
MAX_BODY = 64 * 1024
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
                               "base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def friendly(exc: TelegramError) -> str:
    s = str(exc)
    if "HTTP 401" in s or "HTTP 404" in s:
        return "Token geçersiz. BotFather'ın verdiği token'ı eksiksiz yapıştır."
    if "chat not found" in s:
        return "Sohbet bulunamadı. Önce Telegram'da bota /start yaz."
    if "HTTP 403" in s:
        return "Bot bu sohbete yazamıyor (engellenmiş ya da gruptan çıkarılmış olabilir)."
    if "HTTP 409" in s:
        return "Bu bot başka bir yerde kullanılıyor (ör. n8n). BotFather'dan yeni bir bot oluştur."
    if "denemede başarısız" in s:
        return "Telegram'a ulaşılamadı. İnternet bağlantısını kontrol et."
    return f"Telegram hatası: {s}"


def friendly_reason(reason: str) -> str:
    if reason.startswith("öncelik"):
        return "önem düzeyi düşük"
    if "notify=" in reason:
        return "bu sınav kapalı"
    if reason.startswith("bilinmeyen"):
        return "tanınmayan sınavlar kapalı"
    return reason


class Panel:
    """Panelin iş mantığı (HTTP'den bağımsız)."""

    def __init__(self, load_settings, scheduler: Scheduler, telegram_factory=Telegram, runner=run):
        self.load = load_settings
        self.scheduler = scheduler
        self.telegram = telegram_factory
        self.runner = runner
        self._running = threading.Event()
        self._start_lock = threading.Lock()
        self.run_error: str | None = None

    # ---- okuma ------------------------------------------------------------
    def snapshot(self) -> dict:
        s = self.load()
        st = State.load(s.state_path)
        base = Classifier.from_dir(s.config_dir)
        now = datetime.now(timezone.utc)
        saved = s.store.read()
        items = []
        for e in st.seen.values():
            exam, event = base.classify_exam(e["title"]), base.classify_event(e["title"])
            if e.get("sent"):
                status = "sent"
            elif e.get("pending"):
                status = "pending"
            elif e.get("reason") == "bootstrap":
                status = "baseline"
            else:
                status = "skipped"
            items.append({
                "url": e["url"], "title": e["title"], "published": e.get("published"),
                "exam": exam.name if exam else None, "exam_id": exam.id if exam else None,
                "emoji": event.emoji, "event": event.label, "status": status,
                "reason": friendly_reason(e.get("reason", "")) if status == "skipped" else "",
            })
        items.sort(key=lambda i: i["published"] or "", reverse=True)
        cal = st.data.get("calendar") or {}
        return {
            "now": now.isoformat(),
            "telegram": {
                "has_token": bool(s.bot_token),
                "bot_username": saved.get("bot_username"),
                "chats": [{"id": c, "name": s.chat_names.get(c, "")} for c in s.chat_ids],
                "ready": s.telegram_ready,
            },
            "status": {
                "bootstrapped": st.bootstrapped,
                "running": self._running.is_set(),
                "last_success": st.data.get("last_success_utc"),
                "next_run": next_slot(now, s.run_time, ZoneInfo(s.tz)).isoformat(),
                "failures": st.data.get("consecutive_failures") or 0,
                "error": self.run_error or self.scheduler.last_error,
                "history": list(reversed(st.data.get("history") or []))[:10],
            },
            "preferences": {
                "run_time": s.run_time, "unknown_policy": s.unknown_policy, "niche_policy": s.niche_policy,
                "min_priority": s.min_priority, "digest_threshold": s.digest_threshold, "enrich": s.enrich,
                "bootstrap_digest_days": s.bootstrap_digest_days, "reminders": s.reminders,
            },
            "calendar": {
                "updated": cal.get("fetched_utc"), "failures": cal.get("failures") or 0,
                "rows": upcoming(st, base.with_overrides(s.exam_notify), s, now.astimezone(ZoneInfo(s.tz)).date()),
            },
            "exams": [{"id": x.id, "name": x.name, "audience": x.audience, "file_notify": x.notify,
                       "override": s.exam_notify.get(x.id)} for x in base.exams],
            "announcements": items,
        }

    def healthy(self) -> bool:
        tick = self.scheduler.last_tick
        # Bir kontrol uzun sürerken (yeniden denemeler) tick gecikebilir; 15 dk tolerans.
        return tick is not None and (datetime.now(timezone.utc) - tick).total_seconds() < 900

    # ---- yazma ------------------------------------------------------------
    def _token(self, s: Settings) -> str:
        if not s.bot_token:
            raise ApiError("Önce bot token'ını kaydet.")
        return s.bot_token

    def set_token(self, body: dict) -> dict:
        token = str(body.get("token", "")).strip()
        if not TOKEN_RE.match(token):
            raise ApiError("Token biçimi yanlış. Örnek: 123456789:AA… (BotFather verir)")
        s = self.load()
        tg = self.telegram(token)
        try:
            me = tg.get_me()
            if tg.get_webhook_url():
                raise ApiError("Bu bot başka bir serviste (ör. n8n) kullanılıyor. BotFather'dan yeni bir bot oluştur.")
        except TelegramError as exc:
            raise ApiError(friendly(exc)) from exc
        finally:
            tg.close()
        values = {"bot_token": token, "bot_username": me.get("username")}
        if not s.bot_token or s.bot_token.split(":")[0] != token.split(":")[0]:
            values.update({"chat_ids": [], "chat_names": {}})  # farklı bot: eski sohbetler geçersiz
        else:
            values.update({"chat_ids": s.chat_ids, "chat_names": s.chat_names})
        s.store.update(values)
        return {"message": f"Bağlandı: @{me.get('username')}"}

    def remove_token(self, body: dict) -> dict:
        s = self.load()
        s.store.update({"bot_token": None, "bot_username": None, "chat_ids": None, "chat_names": None})
        if self.load().bot_token:
            raise ApiError("Kayıtlı token silindi ama .env ya da ortam değişkeninde başka bir token var.")
        return {"message": "Telegram bağlantısı kaldırıldı."}

    def discover(self, body: dict) -> dict:
        tg = self.telegram(self._token(self.load()))
        try:
            chats = discover_chats(tg.get_updates())
        except TelegramError as exc:
            raise ApiError(friendly(exc)) from exc
        finally:
            tg.close()
        return {"chats": [{"id": k, "name": v} for k, v in chats.items()]}

    def set_chats(self, body: dict) -> dict:
        chats = body.get("chats")
        if not isinstance(chats, list) or len(chats) > 20:
            raise ApiError("Sohbet listesi geçersiz.")
        ids, names = [], {}
        for c in chats:
            cid = str(c.get("id", "")) if isinstance(c, dict) else ""
            if not CHAT_RE.match(cid):
                raise ApiError("Sohbet numarası geçersiz.")
            if cid not in ids:
                ids.append(cid)
                names[cid] = str(c.get("name", ""))[:100]
        s = self.load()
        self._token(s)
        s.store.update({"chat_ids": ids, "chat_names": names})
        return {"message": "Sohbet seçimi kaydedildi."}

    def test_message(self, body: dict) -> dict:
        s = self.load()
        tg = self.telegram(self._token(s))
        if not s.chat_ids:
            raise ApiError("Önce bir sohbet seç.")
        try:
            for chat in s.chat_ids:
                tg.send(chat, "✅ Bot çalışıyor — ÖSYM duyuru bildirimleri bu sohbete gelecek.")
        except TelegramError as exc:
            raise ApiError(friendly(exc)) from exc
        finally:
            tg.close()
        return {"message": f"Test mesajı {len(s.chat_ids)} sohbete gönderildi."}

    def set_preferences(self, body: dict) -> dict:
        s = self.load()
        prefs = dict(s.store.read().get("preferences") or {})
        prefs.update(validate_preferences(body))
        s.store.update({"preferences": prefs})
        return {"message": "Ayarlar kaydedildi."}

    def set_exam(self, body: dict) -> dict:
        s = self.load()
        exam_id, notify = body.get("id"), body.get("notify")
        if exam_id not in {e.id for e in Classifier.from_dir(s.config_dir).exams}:
            raise ApiError("Bilinmeyen sınav.")
        if notify not in ("true", "false", "default", None):
            raise ApiError("Geçersiz seçim.")
        s.store.set_exam(exam_id, notify)
        return {"message": "Kaydedildi."}

    def run_now(self, body: dict) -> dict:
        settings = self.load()
        if not settings.telegram_ready:
            raise ApiError("Önce Telegram kurulumunu tamamla.")
        with self._start_lock:
            if self._running.is_set():
                raise ApiError("Kontrol zaten çalışıyor.", 409)
            self._running.set()

        def work():
            try:
                rc = self.runner(settings, trigger="manual")
                self.run_error = "Başka bir kontrol zaten çalışıyordu." if rc == EXIT_BUSY else None
            except Exception as exc:
                log.exception("elle başlatılan kontrol başarısız")
                self.run_error = f"{type(exc).__name__}: {exc}"
            finally:
                self._running.clear()

        threading.Thread(target=work, name="manual-run", daemon=True).start()
        return {"message": "Kontrol başladı."}

    @property
    def actions(self) -> dict:
        return {
            "/api/telegram/token": self.set_token,
            "/api/telegram/remove": self.remove_token,
            "/api/telegram/discover": self.discover,
            "/api/telegram/chats": self.set_chats,
            "/api/telegram/test": self.test_message,
            "/api/preferences": self.set_preferences,
            "/api/exam": self.set_exam,
            "/api/run": self.run_now,
        }


def make_handler(panel: Panel, allowed_hosts: set[str]):
    class Handler(BaseHTTPRequestHandler):
        server_version = "osymbot"
        sys_version = ""
        timeout = 30

        def log_message(self, fmt, *args):
            log.debug(fmt, *args)

        def _reply(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for k, v in SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, data: dict) -> None:
            self._reply(status, json.dumps(data, ensure_ascii=False).encode(), "application/json; charset=utf-8")

        def _host_ok(self) -> bool:
            try:
                name = urlsplit("//" + self.headers.get("Host", "")).hostname
            except ValueError:
                return False
            return name in allowed_hosts

        def do_GET(self):
            if not self._host_ok():
                return self._json(403, {"error": "izin verilmeyen adres"})
            path = urlsplit(self.path).path
            if path in FILES:
                name, ctype = FILES[path]
                return self._reply(200, (STATIC / name).read_bytes(), ctype)
            if path == "/api/health":
                ok = panel.healthy()
                return self._json(200 if ok else 503, {"ok": ok})
            if path == "/api/state":
                try:
                    return self._json(200, panel.snapshot())
                except Exception as exc:
                    log.exception("durum okunamadı")
                    return self._json(500, {"error": f"Durum okunamadı: {type(exc).__name__}"})
            return self._json(404, {"error": "bulunamadı"})

        def do_POST(self):
            self.close_connection = True
            origin = self.headers.get("Origin")
            if (not self._host_ok() or self.headers.get("X-Osymbot") != "1"
                    or (origin is not None and origin != f"http://{self.headers.get('Host')}")
                    or self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json"):
                return self._json(403, {"error": "istek reddedildi"})
            action = panel.actions.get(urlsplit(self.path).path)
            if action is None:
                return self._json(404, {"error": "bulunamadı"})
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 <= length <= MAX_BODY:
                    return self._json(413, {"error": "istek çok büyük"})
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._json(400, {"error": "geçersiz istek"})
            try:
                return self._json(200, action(body))
            except ApiError as exc:
                return self._json(exc.status, {"error": str(exc)})
            except InvalidSetting as exc:
                return self._json(400, {"error": str(exc)})
            except Exception:
                log.exception("panel isteği başarısız: %s", self.path)
                return self._json(500, {"error": "Beklenmeyen hata; ayrıntı konteyner logunda."})

    return Handler


def serve(load_settings, host: str, port: int) -> int:
    hosts = {"localhost", "127.0.0.1", "::1"}
    hosts |= {h.strip().lower() for h in os.environ.get("PANEL_ALLOWED_HOSTS", "").split(",") if h.strip()}
    scheduler = Scheduler(load_settings)
    httpd = ThreadingHTTPServer((host, port), make_handler(Panel(load_settings, scheduler), hosts))
    httpd.daemon_threads = True

    def stop(*_):
        scheduler.stop()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    scheduler.start()
    log.info("panel dinliyor: %s:%d", host, port)
    httpd.serve_forever()
    httpd.server_close()
    return 0
