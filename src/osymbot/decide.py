"""Gönder / gönderme kararı."""

from __future__ import annotations

from dataclasses import dataclass

from .classify import Classifier, Event, Exam
from .config import PRIORITY_RANK, Settings
from .parser import Announcement

UNKNOWN_TAG = "❓ Sınıflandırılamadı"


@dataclass(frozen=True)
class Decision:
    ann: Announcement
    exam: Exam | None
    event: Event
    tag: str
    send: bool
    reason: str

    @property
    def unknown(self) -> bool:
        return self.exam is None


def decide(ann: Announcement, classifier: Classifier, settings: Settings) -> Decision:
    exam = classifier.classify_exam(ann.title)
    event = classifier.classify_event(ann.title)

    if exam is None:
        # Bilinmeyen sınavlarda MIN_PRIORITY uygulanmaz: kullanıcı yeni sınavı görsün.
        send = settings.unknown_policy == "send"
        return Decision(ann, None, event, UNKNOWN_TAG, send,
                        "bilinmeyen sınav" + ("" if send else " (UNKNOWN_POLICY=skip)"))

    if exam.notify == "default":
        send = (settings.niche_policy == "send") if exam.audience == "niche" else True
        reason = f"{exam.audience} sınav, notify=default" + (
            f", NICHE_POLICY={settings.niche_policy}" if exam.audience == "niche" else "")
    else:
        send = exam.notify == "true"
        reason = f"notify={exam.notify}"

    if send and PRIORITY_RANK[event.priority] < PRIORITY_RANK[settings.min_priority]:
        send = False
        reason = f"öncelik {event.priority} < MIN_PRIORITY={settings.min_priority}"

    return Decision(ann, exam, event, exam.name, send, reason)
