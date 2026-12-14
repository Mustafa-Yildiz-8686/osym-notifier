from datetime import date

import pytest

from conftest import make_list_html
from osymbot.parser import (ParseAnomaly, canonical_url, check_counts, parse_announcements,
                            parse_detail_summary, parse_tr_date, url_key)

BASE = "https://osym.gov.tr"


def test_live_fixture_count_and_first_items(live_html):
    items = parse_announcements(live_html, BASE, 2026)
    assert len(items) == 481
    assert all(a.published is not None for a in items)
    assert all(a.year == 2026 for a in items)

    a0, a1, a2 = items[:3]
    assert a0.title == "2026-GUY/2 ile 2026-YDS/2 İçin Sınav Günü Açık Tutulacak İl/İlçe Nüfus Müdürlükleri"
    assert a0.url == "https://osym.gov.tr/2026-guy2-ile-2026-yds2-icin-sinav-gunu-acik-tutulacak-ililce-nufus-mudurlukleri"
    assert a0.published == date(2026, 11, 19)
    assert a0.raw_date_text == "19 Kasım 2026"
    # Aynı başlık, farklı URL (zaman damgalı) — parser ikisini de döndürür, tekilleştirme state'te.
    assert a1.title == a0.title and a1.url.endswith("-20261117143822082")
    assert a2.title == "2026-Sayıştay Eleme Sınavı Sonuçları Açıklandı"
    assert a2.published == date(2026, 11, 19)

    ales = next(a for a in items if a.url.endswith("/2026-ales3-sinava-giris-belgeleri-erisime-acildi"))
    assert ales.title == "2026-ALES/3: Sınava Giriş Belgeleri Erişime Açıldı"
    assert ales.published == date(2026, 11, 18)
    assert items[-1].published == date(2026, 1, 1)


def test_missing_container_raises():
    with pytest.raises(ParseAnomaly):
        parse_announcements("<html><body><p>Bakım çalışması</p></body></html>", BASE, 2026)


def test_empty_list_then_check_counts_raises():
    items = parse_announcements(make_list_html([]), BASE, 2026)
    assert items == []
    with pytest.raises(ParseAnomaly):
        check_counts({2026: 0}, {})


def test_duplicate_links_deduped_and_bad_date_kept():
    html = make_list_html([
        ("/a-duyuru/", "A Duyuru", 5, "Mart 2026"),
        ("/a-duyuru", "A Duyuru", 5, "Mart 2026"),
        ("/b", "B Duyuru", 99, "Foo 2026"),
    ])
    items = parse_announcements(html, BASE, 2026)
    assert [a.url for a in items] == [f"{BASE}/a-duyuru", f"{BASE}/b"]
    assert items[0].published == date(2026, 3, 5)
    assert items[1].published is None  # atılmaz, None ile alınır


def test_check_counts_drop_below_half():
    check_counts({2026: 300}, {"2026": 481})
    with pytest.raises(ParseAnomaly):
        check_counts({2026: 200}, {"2026": 481})
    # Yeni yıl sayfası (önceki sayısı yok) boş olabilir; önceki yıl doluysa sorun değil.
    check_counts({2026: 481, 2027: 0}, {"2026": 481})
    # Ocak başında yeni yıl sayfasındaki birkaç duyurunun oynaması anomali değil.
    check_counts({2026: 481, 2027: 2}, {"2026": 481, "2027": 5})


@pytest.mark.parametrize("text,expected", [
    ("18 Kasım 2026", date(2026, 11, 18)),
    ("1 Ocak 2026", date(2026, 1, 1)),
    ("3 Şubat 2027", date(2027, 2, 3)),
    ("29 AĞUSTOS 2026", date(2026, 8, 29)),
    ("5 Eylül 2026", date(2026, 9, 5)),
    ("12 Aralık 2026", date(2026, 12, 12)),
    ("x 25.06.2026 y", date(2026, 6, 25)),
    ("bozuk", None),
])
def test_parse_tr_date(text, expected):
    assert parse_tr_date(text) == expected


def test_canonical_url_and_key():
    assert canonical_url(BASE, "/Foo-Bar/#x") == "https://osym.gov.tr/Foo-Bar"
    assert url_key("https://osym.gov.tr/TR,34136/2026-STS.html/") == "/tr,34136/2026-sts.html"


def test_detail_summary():
    html = ('<html><head><meta name="description" content="DUYURU&#xD;&#xA;(19 Kas&#x131;m 2026)&#xD;&#xA;'
            '&#xD;&#xA;2026-ALES/3: Başlık&#xD;&#xA;&#xD;&#xA;29 Kasım 2026&#xA0;tarihinde uygulanacak sınav">'
            '</head></html>')
    assert parse_detail_summary(html, "2026-ALES/3: Başlık") == "29 Kasım 2026 tarihinde uygulanacak sınav"
    assert parse_detail_summary("<html></html>", "x") is None
