"""JSON state: görülen duyurular, HTTP önbellek başlıkları, sağlık sayaçları. Atomik yazılır."""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .classify import normalize
from .parser import Announcement, url_key
from .store import write_json_atomic

STATE_VERSION = 1
PRUNE_DAYS = 400


def utc_now_iso(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(s: str | None) -> datetime | None:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def secondary_key(title: str, published: date | None) -> str:
    """Aynı duyuru iki URL biçiminde görünebilir → başlık+tarih özeti."""
    raw = f"{normalize(title)}|{published.isoformat() if published else ''}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _empty() -> dict:
    return {
        "version": STATE_VERSION,
        "bootstrapped": False,
        "last_success_utc": None,
        "last_item_count": None,
        "last_counts": {},
        "http": {},
        "robots": None,
        "consecutive_failures": 0,
        "last_alert_utc": None,
        "alert_active": False,
        "history": [],
        "calendar": {},
        "reminders": {},
        "seen": {},
    }


class State:
    def __init__(self, path: Path, data: dict | None = None, existed: bool = False):
        self.path = Path(path)
        self.data = _empty()
        if data:
            self.data.update(data)
        self.existed = existed
        self._rebuild_index()

    @classmethod
    def load(cls, path: Path) -> "State":
        path = Path(path)
        if not path.is_file():
            return cls(path)
        with path.open(encoding="utf-8") as f:
            data = json.load(f)
        return cls(path, data, existed=True)

    def _rebuild_index(self) -> None:
        self._skeys: dict[str, str] = {}
        for key, entry in self.seen.items():
            if entry.get("skey"):
                self._skeys[entry["skey"]] = key

    # ---- erişimciler ------------------------------------------------------
    @property
    def seen(self) -> dict:
        return self.data["seen"]

    @property
    def bootstrapped(self) -> bool:
        return bool(self.data.get("bootstrapped"))

    def lookup_key(self, ann: Announcement) -> str | None:
        """Bu duyurunun (birincil ya da ikincil anahtarla) state'teki anahtarı; yoksa None."""
        key = url_key(ann.url)
        if key in self.seen:
            return key
        key = self._skeys.get(secondary_key(ann.title, ann.published))
        return key if key in self.seen else None

    def lookup(self, ann: Announcement) -> dict | None:
        key = self.lookup_key(ann)
        return self.seen[key] if key else None

    def is_new(self, ann: Announcement) -> bool:
        return self.lookup(ann) is None

    def pending(self) -> list[tuple[Announcement, dict]]:
        """Gönderilmesi gerekip henüz tüm chat'lere ulaşmamış duyurular."""
        out = []
        for entry in self.seen.values():
            if entry.get("pending"):
                pub = entry.get("published")
                ann = Announcement(
                    url=entry["url"], title=entry["title"],
                    published=date.fromisoformat(pub) if pub else None,
                    raw_date_text=entry.get("raw_date_text", ""), year=int(entry.get("year") or 0),
                )
                out.append((ann, entry))
        return out

    # ---- güncelleme -------------------------------------------------------
    def mark(self, ann: Announcement, *, sent: bool, sent_to: list[str] | None = None,
             pending: bool = False, reason: str = "", now: datetime | None = None) -> dict:
        key = self.lookup_key(ann) or url_key(ann.url)
        entry = self.seen.setdefault(key, {"first_seen_utc": utc_now_iso(now)})
        skey = secondary_key(ann.title, ann.published)
        entry.update({
            "url": entry.get("url", ann.url),
            "title": ann.title,
            "published": ann.published.isoformat() if ann.published else None,
            "raw_date_text": ann.raw_date_text,
            "year": ann.year,
            "skey": skey,
            "sent": sent,
            "sent_to": sorted(set(sent_to or [])),
            "pending": pending,
        })
        if reason:
            entry["reason"] = reason
        else:
            entry.pop("reason", None)
        self._skeys[skey] = key
        return entry

    def prune(self, now: datetime | None = None, days: int = PRUNE_DAYS) -> int:
        cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
        old = [k for k, v in self.seen.items()
               if not v.get("pending") and (parse_iso(v.get("first_seen_utc")) or cutoff) < cutoff]
        for k in old:
            del self.seen[k]
        if old:
            self._rebuild_index()
        return len(old)

    def save(self) -> None:
        write_json_atomic(self.path, self.data)
        self.existed = True
