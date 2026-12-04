from dataclasses import replace
from datetime import date

import pytest

from osymbot.classify import Classifier
from osymbot.decide import UNKNOWN_TAG, decide
from osymbot.parser import Announcement


def ann(title):
    return Announcement(url="https://osym.gov.tr/x", title=title, published=date(2026, 11, 19),
                        raw_date_text="19 Kasım 2026", year=2026)


OPEN_HIGH = "2026-ALES/3: Sınava Giriş Belgeleri Erişime Açıldı"
NICHE_HIGH = "2026-TUS 2. Dönem: Sınav Sonuçları Açıklandı"
OPEN_LOW = "2026-YDS/2 İçin Sınav Günü Açık Tutulacak İl/İlçe Nüfus Müdürlükleri"
UNKNOWN_LOW = "2027-XYZ Sınavı: Açık Tutulacak Nüfus Müdürlükleri"
UNKNOWN_OTHER = "Milli Eğitim Bakanlığı'ndan Duyuru: Adayların Dikkatine"


@pytest.mark.parametrize("title,niche_policy,unknown_policy,min_priority,expected", [
    (OPEN_HIGH, "skip", "send", "medium", True),
    (NICHE_HIGH, "skip", "send", "medium", False),
    (NICHE_HIGH, "send", "send", "medium", True),
    (OPEN_LOW, "skip", "send", "medium", False),
    (OPEN_LOW, "skip", "send", "low", True),
    (UNKNOWN_OTHER, "skip", "send", "medium", True),
    (UNKNOWN_OTHER, "skip", "skip", "medium", False),
    (UNKNOWN_LOW, "skip", "send", "high", True),   # bilinmeyende MIN_PRIORITY uygulanmaz
    (OPEN_HIGH, "skip", "send", "high", True),
])
def test_policies(classifier, settings, title, niche_policy, unknown_policy, min_priority, expected):
    s = replace(settings, niche_policy=niche_policy, unknown_policy=unknown_policy, min_priority=min_priority)
    assert decide(ann(title), classifier, s).send is expected


def test_unknown_tag(classifier, settings):
    d = decide(ann(UNKNOWN_OTHER), classifier, settings)
    assert d.unknown and d.tag == UNKNOWN_TAG and d.event.id == "other"


EXAMS = [
    {"id": "tus", "name": "TUS", "patterns": ["(?<![\\w])TUS(?![\\w])"], "audience": "niche", "notify": True},
    {"id": "kpss", "name": "KPSS", "patterns": ["(?<![\\w])KPSS(?![\\w])"], "audience": "open", "notify": False},
    {"id": "ales", "name": "ALES", "patterns": ["ALES"], "audience": "open", "notify": "default"},
]
EVENTS = [{"id": "results", "emoji": "📢", "label": "Sonuç", "priority": "high", "patterns": ["SONUÇ"]}]


def test_row_notify_overrides_policy(settings):
    clf = Classifier.from_dicts(EXAMS, EVENTS)
    s = replace(settings, niche_policy="skip")
    assert decide(ann("2026-TUS Sonuçları"), clf, s).send is True      # niche ama notify: true
    assert decide(ann("2026-KPSS Sonuçları"), clf, s).send is False    # open ama notify: false
    assert decide(ann("2026-ALES Sonuçları"), clf, s).send is True     # open + default → gönder


def test_invalid_config_rejected():
    with pytest.raises(ValueError):
        Classifier.from_dicts([{"id": "x", "patterns": ["("], "audience": "open"}], [])
    with pytest.raises(ValueError):
        Classifier.from_dicts([{"id": "x", "patterns": [], "audience": "everyone"}], [])
    with pytest.raises(ValueError):
        Classifier.from_dicts([], [{"id": "e", "priority": "urgent", "patterns": []}])
