"""Hata sayaçları ve kendine uyarı mesajları."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from .state import State, parse_iso, utc_now_iso

FAILURE_ALERT_THRESHOLD = 3
RECOVERY_TEXT = "✅ ÖSYM botu yeniden çalışıyor."


def _fmt_local(iso: str | None, tz: ZoneInfo) -> str:
    dt = parse_iso(iso)
    return dt.astimezone(tz).strftime("%d.%m.%Y %H:%M") if dt else "hiç"


def record_failure(state: State, reason: str, now: datetime, tz: ZoneInfo, *, immediate: bool) -> str | None:
    """Başarısız çalışmayı kaydet. Uyarı gönderilmesi gerekiyorsa mesaj metnini döndür.

    immediate=True (ayrıştırma anomalisi) → eşik beklenmez. Uyarı günde en fazla 1 kez.
    """
    d = state.data
    d["consecutive_failures"] = int(d.get("consecutive_failures") or 0) + 1
    if not immediate and d["consecutive_failures"] < FAILURE_ALERT_THRESHOLD:
        return None
    last = parse_iso(d.get("last_alert_utc"))
    if last and last.astimezone(tz).date() == now.astimezone(tz).date():
        return None
    return (f"⚠️ ÖSYM botu (scraper uyarısı): {reason}. "
            f"Art arda başarısız çalışma: {d['consecutive_failures']}. "
            f"Son başarılı çalışma: {_fmt_local(d.get('last_success_utc'), tz)}.")


def alert_sent(state: State, now: datetime) -> None:
    state.data["last_alert_utc"] = utc_now_iso(now)
    state.data["alert_active"] = True


def record_success(state: State, now: datetime) -> str | None:
    """Başarılı çalışmayı kaydet. Önceden uyarı gitmişse toparlanma mesajını döndür."""
    d = state.data
    d["consecutive_failures"] = 0
    d["last_success_utc"] = utc_now_iso(now)
    if d.get("alert_active"):
        d["alert_active"] = False
        return RECOVERY_TEXT
    return None
