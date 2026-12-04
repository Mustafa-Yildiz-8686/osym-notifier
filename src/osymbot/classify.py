"""Başlık → (sınav, olay) sınıflandırması. Kurallar config/exams.yaml ve config/events.yaml'da."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

import yaml

from .config import PRIORITY_RANK

_WS = re.compile(r"\s+")


def normalize(s: str) -> str:
    """Türkçe-doğru büyük harf: i→İ, ı→I, sonra upper(); boşluklar teke indirilir."""
    s = unicodedata.normalize("NFC", s).replace("\xa0", " ")
    s = s.replace("i", "İ").replace("ı", "I").upper()
    return _WS.sub(" ", s).strip()


@dataclass(frozen=True)
class Exam:
    id: str
    name: str
    audience: str  # open | niche
    notify: str    # true | false | default
    patterns: tuple[re.Pattern, ...]


@dataclass(frozen=True)
class Event:
    id: str
    emoji: str
    label: str
    priority: str
    patterns: tuple[re.Pattern, ...] = ()


OTHER_EVENT = Event(id="other", emoji="🔔", label="Duyuru", priority="medium")


def _notify_value(v) -> str:
    if v is True or str(v).lower() == "true":
        return "true"
    if v is False or str(v).lower() == "false":
        return "false"
    if str(v).lower() == "default":
        return "default"
    raise ValueError(f"notify değeri geçersiz: {v!r} (true | false | default)")


def _compile(patterns, where: str) -> tuple[re.Pattern, ...]:
    out = []
    for p in patterns:
        try:
            # Düz metin desenleri normalize edilip kaçışlanır; regex desenleri olduğu gibi derlenir
            # (normalize, \w gibi kaçışları bozar — regex desenlerini BÜYÜK harfle yaz).
            out.append(re.compile(p if _looks_regex(p) else re.escape(normalize(p))))
        except re.error as exc:
            raise ValueError(f"{where}: geçersiz regex {p!r}: {exc}") from exc
    return tuple(out)


def _looks_regex(p: str) -> bool:
    return any(ch in p for ch in "\\()[]?*+|{}^$")


class Classifier:
    def __init__(self, exams: list[Exam], events: list[Event]):
        self.exams = exams
        self.events = events

    @classmethod
    def from_dir(cls, config_dir: Path) -> "Classifier":
        exams_doc = yaml.safe_load((config_dir / "exams.yaml").read_text(encoding="utf-8")) or {}
        events_doc = yaml.safe_load((config_dir / "events.yaml").read_text(encoding="utf-8")) or {}
        return cls.from_dicts(exams_doc.get("exams", []), events_doc.get("events", []))

    @classmethod
    def from_dicts(cls, exams: list[dict], events: list[dict]) -> "Classifier":
        ex = []
        for e in exams:
            audience = str(e.get("audience", "open")).lower()
            if audience not in ("open", "niche"):
                raise ValueError(f"exams.yaml {e.get('id')}: audience open | niche olmalı")
            ex.append(Exam(id=str(e["id"]), name=str(e.get("name", e["id"])), audience=audience,
                           notify=_notify_value(e.get("notify", "default")),
                           patterns=_compile(e.get("patterns", []), f"exams.yaml {e['id']}")))
        ev = []
        for e in events:
            prio = str(e.get("priority", "medium")).lower()
            if prio not in PRIORITY_RANK:
                raise ValueError(f"events.yaml {e.get('id')}: priority high | medium | low olmalı")
            ev.append(Event(id=str(e["id"]), emoji=str(e.get("emoji", "🔔")), label=str(e.get("label", e["id"])),
                            priority=prio, patterns=_compile(e.get("patterns", []), f"events.yaml {e['id']}")))
        return cls(ex, ev)

    def with_overrides(self, overrides: dict[str, str]) -> "Classifier":
        """Panelden seçilen notify değerlerini uygula (exams.yaml değişmez)."""
        if not overrides:
            return self
        return Classifier([replace(e, notify=overrides.get(e.id, e.notify)) for e in self.exams], self.events)

    def classify_exam(self, title: str) -> Exam | None:
        t = normalize(title)
        for exam in self.exams:
            if any(p.search(t) for p in exam.patterns):
                return exam
        return None

    def classify_event(self, title: str) -> Event:
        t = normalize(title)
        for event in self.events:
            if any(p.search(t) for p in event.patterns):
                return event
        return OTHER_EVENT
