"""Panelden değiştirilen ayarlar: data/settings.json (0600, atomik) + süreçler arası kilit."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: yalnızca süreç içi kilit
    fcntl = None

TOKEN_RE = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
CHAT_RE = re.compile(r"^-?\d{1,20}$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
CHOICES = {
    "unknown_policy": ("send", "skip"),
    "niche_policy": ("send", "skip"),
    "min_priority": ("high", "medium", "low"),
}
INT_RANGES = {"digest_threshold": (1, 20), "max_items_per_message": (1, 20), "bootstrap_digest_days": (0, 30)}
BOOLS = ("enrich", "reminders")
PREFERENCE_KEYS = (*CHOICES, *INT_RANGES, "run_time", *BOOLS)


class InvalidSetting(ValueError):
    pass


def write_json_atomic(path: Path, data) -> None:
    """Geçici dosya (0600) → os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def validate_preferences(values: dict) -> dict:
    out = {}
    for key, v in values.items():
        if key in CHOICES:
            if v not in CHOICES[key]:
                raise InvalidSetting(f"{key} geçersiz")
        elif key in INT_RANGES:
            lo, hi = INT_RANGES[key]
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                raise InvalidSetting(f"{key} {lo} ile {hi} arasında bir tam sayı olmalı")
        elif key == "run_time":
            if not isinstance(v, str) or not TIME_RE.match(v):
                raise InvalidSetting("Saat SS:DD biçiminde olmalı (ör. 12:00)")
        elif key in BOOLS:
            if not isinstance(v, bool):
                raise InvalidSetting(f"{key} true/false olmalı")
        else:
            raise InvalidSetting(f"bilinmeyen ayar: {key}")
        out[key] = v
    return out


class SettingsStore:
    _lock = threading.Lock()

    def __init__(self, path: Path):
        self.path = Path(path)

    def read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(data, dict):
            raise ValueError(f"{self.path} bozuk")
        return data

    def update(self, values: dict) -> dict:
        """Verilen anahtarları yaz; değeri None olan anahtar silinir."""
        with self._lock:
            data = self.read()
            for k, v in values.items():
                if v is None:
                    data.pop(k, None)
                else:
                    data[k] = v
            write_json_atomic(self.path, data)
            return data

    def set_exam(self, exam_id: str, notify: str | None) -> None:
        with self._lock:
            data = self.read()
            overrides = dict(data.get("exam_notify") or {})
            if notify is None:
                overrides.pop(exam_id, None)
            else:
                overrides[exam_id] = notify
            data["exam_notify"] = overrides
            write_json_atomic(self.path, data)


class Busy(Exception):
    """Başka bir kontrol zaten çalışıyor."""


_local = threading.Lock()


@contextmanager
def run_lock(path: Path):
    """Aynı anda tek kontrol (panel düğmesi, zamanlayıcı, cron, docker exec)."""
    if not _local.acquire(blocking=False):
        raise Busy()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as f:
            if fcntl:
                try:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as exc:
                    raise Busy() from exc
            yield
    finally:
        _local.release()
