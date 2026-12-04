"""Günlük zamanlayıcı. Bilgisayar kapalıyken kaçan kontrol, açılınca bir kez yapılır."""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .app import run
from .config import Settings
from .state import State, parse_iso

log = logging.getLogger(__name__)

TICK_SECONDS = 20
RETRYABLE = ("network", "telegram")
RETRY_DELAYS = (timedelta(minutes=10), timedelta(minutes=30), timedelta(hours=1))
ERROR_BACKOFF = timedelta(hours=1)
# Açılışta ya da uykudan uyanınca ağ (DNS, Wi-Fi) birkaç saniye/dakika hazır olmayabilir;
# kaçan kontrol hemen başlarsa boşuna "ağ hatası" olur. Bu yüzden kısa bir süre beklenir.
WAKE_GRACE = timedelta(minutes=2)
SLEEP_GAP = timedelta(minutes=5)


def last_slot(now: datetime, run_time: str, tz: ZoneInfo) -> datetime:
    """Şu andan önceki (ya da tam şu anki) en son planlı zaman, UTC."""
    local = now.astimezone(tz)
    h, m = map(int, run_time.split(":"))
    slot = local.replace(hour=h, minute=m, second=0, microsecond=0)
    if slot > local:
        slot = (slot - timedelta(days=1)).replace(hour=h, minute=m)
    return slot.astimezone(timezone.utc)


def next_slot(now: datetime, run_time: str, tz: ZoneInfo) -> datetime:
    local = last_slot(now, run_time, tz).astimezone(tz)
    h, m = map(int, run_time.split(":"))
    return (local + timedelta(days=1)).replace(hour=h, minute=m).astimezone(timezone.utc)


def decide_run(state: State, settings: Settings, now: datetime, started_at: datetime) -> tuple[bool, bool]:
    """(çalıştırılsın mı, bu bir yeniden deneme mi)"""
    if not settings.telegram_ready:
        return False, False
    slot = last_slot(now, settings.run_time, ZoneInfo(settings.tz))
    if not state.bootstrapped and slot < started_at:
        return False, False  # ilk kontrolü kullanıcı panelden başlatır; başlatmazsa sıradaki saatte yapılır
    attempts = [h for h in state.data.get("history", []) if (parse_iso(h.get("utc")) or slot) >= slot
                and h.get("utc")]
    if not attempts:
        return True, False
    last = attempts[-1]
    if last["outcome"] not in RETRYABLE:
        return False, False  # başarılı, ya da tekrar denemenin anlamı yok (engel, yapı değişikliği)
    if len(attempts) > len(RETRY_DELAYS):
        return False, False
    return now >= parse_iso(last["utc"]) + RETRY_DELAYS[len(attempts) - 1], True


class Scheduler:
    def __init__(self, load_settings, runner=run, wake_grace: timedelta = WAKE_GRACE):
        self.load_settings = load_settings
        self.runner = runner
        self.wake_grace = wake_grace
        self.started_at = datetime.now(timezone.utc)
        self.last_error: str | None = None
        self.last_tick: datetime | None = None
        self._not_before: datetime | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def tick(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        prev, self.last_tick = self.last_tick, now
        if self.wake_grace and (prev is None or now - prev > SLEEP_GAP):  # yeni açıldı ya da uykudan uyandı
            self._not_before = max(self._not_before or now, now + self.wake_grace)
        if self._not_before and now < self._not_before:
            return False
        try:
            settings = self.load_settings()
            go, retry = decide_run(State.load(settings.state_path), settings, now, self.started_at)
            if not go:
                return False
            log.info("planlı kontrol başlıyor%s", " (yeniden deneme)" if retry else "")
            self.runner(settings, trigger="retry" if retry else "schedule", count_failure=not retry)
            self.last_error, self._not_before = None, None
            return True
        except Exception as exc:
            log.exception("planlı kontrol beklenmedik şekilde başarısız")
            self.last_error = f"{type(exc).__name__}: {exc}"
            self._not_before = now + ERROR_BACKOFF
            return False

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.tick()
            self._stop.wait(TICK_SECONDS)
