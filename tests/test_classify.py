import pytest

from osymbot.classify import normalize
from osymbot.parser import parse_announcements

# Gerçek başlıklar ve beklenen sonuçlar.
CASES = [
    ("2026-ALES/3: Sınava Giriş Belgeleri Erişime Açıldı", "ales", "admit_card"),
    ("2026-GUY/2 Sınava Giriş Belgeleri Erişime Açıldı", "guy", "admit_card"),
    ("2026 KPSS Ön Lisans Sınavı: Branş Bazında Sıralamalar", "kpss", "ranking"),
    ("2026-YDS/2 Sınava Giriş Belgeleri Erişime Açıldı", "yds", "admit_card"),
    ("2026 Elektronik İngilizce Yeterlik Sınavı/Electronic-Test of English Proficiency (e-TEP 2026/4): "
     "Sınava Giriş Belgeleri Erişime Açıldı", "etep", "admit_card"),
    ("2026-YKS: Sınav Sonuçları Açıklandı", "yks", "results"),
    ("2026-YDUS: Sınav Sonuçları Açıklandı", "ydus", "results"),
    ("2026-STS Öğretmenlik: Sınav Sonuçları Açıklandı", "sts", "results"),
    ("e-YÖKDİL 2026/3 (İngilizce-Fen Bilimleri): Sonuçları Açıklandı", "yokdil", "results"),
    ("2025-YKS Kapsamında Spor Bilimleri İçin Özel Yetenek Sınavı (ÖZYES): Sınav Sonuçları Açıklandı", "ozyes", "results"),
    # İki niche sınav birlikte: exams.yaml'da dus, sts'den önce → dus kazanır (sabitlendi).
    ("2026-DUS 1. Dönem ve 2026-STS Diş Hekimliği 1. Dönem: Sınav Sonuçları Açıklandı", "dus", "results"),
    ("2026-AGS ve 2026-ÖABT: Sınav Günü Açık Tutulacak İl/İlçe Nüfus Müdürlükleri", "meb_ags", "nufus"),
    ("2026 Türkiye Yurt Dışından Öğrenci Kabul Sınavı (2026-TR-YÖS/2) Başvurularının Alınması/Applications for "
     "the 2026 Foreign Student Exam", "tryos", "apply_open"),
    ("2026 Türkiye Yurt Dışından Öğrenci Kabul Sınavı (2026-TR-YÖS/1): Başvuru Süresinin Uzatılması", "tryos", "apply_extend"),
    ("2026-TUS 2. Dönem: Tercihlerin Alınması", "tus", "placement"),
    ("Milli Eğitim Bakanlığı'ndan Duyuru: Yurt Dışında Yükseköğrenim Görmek İsteyen Adayların Dikkatine", None, "other"),
    ("2026-EKPSS Kura Sonuçları", "ekpss", "results"),
    # Gerçek sitede (19.11.2026) görülen ek örnekler:
    ("2026-ALES/3: Başvuruların Alınması", "ales", "apply_open"),
    ("2026-KPSS Ortaöğretim Sınavı: Cevap Kâğıtları ve Aday Cevapları Erişime Açıldı", "kpss", "answer_key"),
    ("2026-Sayıştay Eleme Sınavı Sonuçları Açıklandı", "kurum", "results"),
    ("2026-GUY/2 ile 2026-YDS/2 İçin Sınav Günü Açık Tutulacak İl/İlçe Nüfus Müdürlükleri", "yds", "nufus"),
    ("2026-YKS Ek Yerleştirme Sonuçlarına İlişkin Sayısal Bilgiler", "yks", "ranking"),
    ("2026-YKS Ek Yerleştirme: Tercihlerin Alınması", "yks", "placement"),
    ("Ölçme, Seçme ve Yerleştirme Merkezi Başkanlığı Sözleşmeli Bilişim Personeli Alımı Mülakat Sonuçları", "kurum", "results"),
    ("2026-Yükseköğretim Programları Ek Yerleştirme Kılavuzu ve Tablolar", "yks_ek", "placement"),
    ("2026 Elektronik Yabancı Dil Olarak Türkçe Sınavı (e-YDTS): Başvuruların Alınması", "ydts", "apply_open"),
    ("2026-MSÜ Sınavı: Geç Başvurular Alınacak", "msu", "late_apply"),
    ("2026-ALES/1: Kılavuz ve Başvuru Bilgileri", "ales", "guide"),
    ("2026-KPSS Lisans: Sınav Tarihinde Değişiklik", "kpss", "reschedule"),
    ("2026-HMGS/1: Yeniden Değerlendirme Sonuçları", "hmgs", "results"),
]


@pytest.mark.parametrize("title,exam_id,event_id", CASES)
def test_real_titles(classifier, title, exam_id, event_id):
    exam = classifier.classify_exam(title)
    assert (exam.id if exam else None) == exam_id
    assert classifier.classify_event(title).id == event_id


def test_nufus_is_low_priority(classifier):
    assert classifier.classify_event("2026-AGS: Açık Tutulacak İl/İlçe Nüfus Müdürlükleri").priority == "low"


def test_normalize_turkish_upper():
    assert normalize("e-yökdil  sınav\xa0iptal") == "E-YÖKDİL SINAV İPTAL"
    assert normalize("ılık İzmir") == "ILIK İZMİR"


@pytest.mark.parametrize("title,expected", [
    ("2026-EKPSS: Başvuruların Alınması", "ekpss"),   # EKPSS içinde KPSS eşleşmemeli
    ("2026-KPSS/2 Tercih", "kpss"),
    ("2026-YDUS Sonuçları", "ydus"),                   # YDUS içinde DUS eşleşmemeli
    ("2026-STATUS raporu", None),                      # STATUS içinde STS/TUS yok
])
def test_code_boundaries(classifier, title, expected):
    exam = classifier.classify_exam(title)
    assert (exam.id if exam else None) == expected


def test_every_live_title_has_an_exam(classifier, live_html):
    """Fixture'daki tüm 2026 başlıkları bilinen bir sınava eşleniyor (regresyon koruması)."""
    unknown = [a.title for a in parse_announcements(live_html, "https://osym.gov.tr", 2026)
               if classifier.classify_exam(a.title) is None]
    assert unknown == []
