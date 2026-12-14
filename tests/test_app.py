"""Uçtan uca: gerçek fixture + sahte fetcher + sahte Telegram."""

import json
from dataclasses import replace
from datetime import datetime, timezone


from osymbot.app import EXIT_OK, EXIT_PARSE_ANOMALY, EXIT_TELEGRAM, run
from osymbot.classify import Classifier
from osymbot.fetcher import FetchError, Page
from osymbot.notifier import TelegramError

NOW = datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc)  # 12:00 İstanbul
CALENDAR = ('<table><tbody id="stTakvimListBody"><tr class="st-takvim-list-row"><td>'
            '<div class="st-takvim-list-sinav-adi">2020-KPSS</div></td>'
            '<td data-label="Başvuru Tarihi">01.01.2020<br>02.01.2020</td></tr></tbody></table>')
MARKER = '<div class="duyuru-list" id="duyuru-kartlar">'


def item(href, title, day=20, my="Kasım 2026"):
    return (f'<a class="duyuru-list-item" href="{href}" title="{title}">'
            f'<div class="duyuru-list-date"><span class="duyuru-list-day">{day}</span>'
            f'<span class="duyuru-list-my">{my}</span></div>'
            f'<div class="duyuru-list-body"><span class="duyuru-list-title">{title}</span></div></a>')


def inject(html, *items):
    assert MARKER in html
    return html.replace(MARKER, MARKER + "".join(items), 1)


class FakeFetcher:
    def __init__(self, pages):
        self.pages = pages  # {year: html | Exception}
        self.requested = []
        self.calendar_requests = 0

    def load_robots(self, cache):
        return {"fetched_utc": "2026-11-20T09:00:00Z", "text": None}

    def fetch(self, url, etag=None, last_modified=None):
        if url.endswith("/Sayfa/SinavTakvimi"):
            self.calendar_requests += 1
            v = self.pages.get("takvim", CALENDAR)
            if isinstance(v, Exception):
                raise v
            return Page(url, 200, v)
        self.requested.append(url)
        year = int(url.rsplit("/", 1)[-1])
        v = self.pages.get(year, FetchError("sayfa yok"))
        if isinstance(v, Exception):
            raise v
        return Page(url, 200, v)

    def close(self):
        pass


class FakeTelegram:
    def __init__(self, fail_chats=()):
        self.sent = []
        self.fail_chats = set(fail_chats)

    def send(self, chat_id, text):
        if chat_id in self.fail_chats:
            raise TelegramError("chat not found")
        self.sent.append((chat_id, text))


def go(settings, html, tg=None, now=NOW, classifier=None, **kw):
    tg = tg or FakeTelegram()
    pages = html if isinstance(html, dict) else {2026: html}
    f = FakeFetcher(pages)
    rc = run(settings, telegram=tg, fetcher=f, now=now, classifier=classifier, **kw)
    return rc, tg, f


def seen(settings):
    return json.loads(settings.state_path.read_text(encoding="utf-8"))["seen"]


NEW_OPEN = item("/2026-kpss-lisans-sinav-sonuclari-aciklandi", "2026-KPSS Lisans: Sınav Sonuçları Açıklandı")
NEW_NICHE = item("/2026-tus-2-donem-sonuclari", "2026-TUS 2. Dönem: Sınav Sonuçları Açıklandı")
NEW_UNKNOWN = item("/yeni-garip-sinav", "2027 Yepyeni Bakanlık Seçme Sınavı: Kılavuz")


def test_bootstrap_is_silent_then_new_item_sent_once(settings, live_html):
    rc, tg, _ = go(settings, live_html)
    assert rc == EXIT_OK and tg.sent == []
    st = json.loads(settings.state_path.read_text(encoding="utf-8"))
    assert st["bootstrapped"] is True and len(st["seen"]) == 474

    rc, tg, _ = go(settings, live_html)
    assert rc == EXIT_OK and tg.sent == []

    html2 = inject(live_html, NEW_OPEN)
    rc, tg, _ = go(settings, html2)
    assert rc == EXIT_OK
    assert len(tg.sent) == 1
    chat, text = tg.sent[0]
    assert chat == "111"
    assert text.startswith("📢 <b>KPSS</b> — Sonuçlar açıklandı")
    assert "📅 20.11.2026" in text and "/2026-kpss-lisans-sinav-sonuclari-aciklandi" in text

    rc, tg, _ = go(settings, html2)
    assert tg.sent == []  # bir daha asla


def test_second_url_format_not_resent(settings, live_html):
    go(settings, inject(live_html, NEW_OPEN))   # bootstrap (içinde NEW_OPEN var)
    dup = item("/TR,99999/2026-kpss-lisans-sinav-sonuclari-aciklandi-20112026.html",
               "2026-KPSS Lisans: Sınav Sonuçları Açıklandı")
    rc, tg, _ = go(settings, inject(live_html, NEW_OPEN, dup))
    assert tg.sent == []


def test_niche_skipped_by_default_but_sent_with_notify_true(settings, live_html, classifier):
    go(settings, live_html)
    rc, tg, _ = go(settings, inject(live_html, NEW_NICHE))
    assert tg.sent == []
    assert seen(settings)["/2026-tus-2-donem-sonuclari"]["sent"] is False

    settings2 = replace(settings, state_path=settings.state_path.with_name("s2.json"))
    go(settings2, live_html)
    custom = Classifier([replace(e, notify="true") if e.id == "tus" else e for e in classifier.exams],
                        classifier.events)
    rc, tg, _ = go(settings2, inject(live_html, NEW_NICHE), classifier=custom)
    assert len(tg.sent) == 1 and "TUS" in tg.sent[0][1]


def test_unknown_exam_sent_with_question_tag(settings, live_html):
    go(settings, live_html)
    rc, tg, _ = go(settings, inject(live_html, NEW_UNKNOWN))
    assert len(tg.sent) == 1
    assert "❓ Sınıflandırılamadı" in tg.sent[0][1]
    assert "config/exams.yaml" in tg.sent[0][1]


def test_telegram_failure_keeps_item_unsent_and_retries(settings, live_html):
    go(settings, live_html)
    html2 = inject(live_html, NEW_OPEN)
    rc, tg, _ = go(settings, html2, tg=FakeTelegram(fail_chats={"111"}))
    assert rc == EXIT_TELEGRAM
    entry = seen(settings)["/2026-kpss-lisans-sinav-sonuclari-aciklandi"]
    assert entry["sent"] is False and entry["pending"] is True

    rc, tg, _ = go(settings, html2)
    assert rc == EXIT_OK and len(tg.sent) == 1
    assert seen(settings)["/2026-kpss-lisans-sinav-sonuclari-aciklandi"]["sent"] is True
    rc, tg, _ = go(settings, html2)
    assert tg.sent == []


def test_multi_chat_partial_success(settings, live_html):
    s = replace(settings, chat_ids=["111", "222"])
    go(s, live_html)
    html2 = inject(live_html, NEW_OPEN)
    rc, tg, _ = go(s, html2, tg=FakeTelegram(fail_chats={"222"}))
    assert [c for c, _ in tg.sent] == ["111"]
    assert seen(s)["/2026-kpss-lisans-sinav-sonuclari-aciklandi"]["sent_to"] == ["111"]
    rc, tg, _ = go(s, html2)
    assert [c for c, _ in tg.sent] == ["222"]  # yalnızca eksik olana


def test_many_new_items_go_as_digest(settings, live_html):
    go(settings, live_html)
    items = [item(f"/yeni-kpss-{i}", f"2026-KPSS/{i}: Tercihlerin Alınması") for i in range(10)]
    rc, tg, _ = go(settings, inject(live_html, *items))
    assert len(tg.sent) == 2  # 10 kayıt, MAX_ITEMS_PER_MESSAGE=8
    assert tg.sent[0][1].startswith("📬 <b>10 yeni ÖSYM duyurusu</b> (1/2)")


def test_parse_anomaly_alerts_once_per_day_and_keeps_state(settings, live_html):
    go(settings, live_html)
    before = seen(settings)
    broken = "<html><body>Bakım</body></html>"
    rc, tg, _ = go(settings, broken)
    assert rc == EXIT_PARSE_ANOMALY
    assert len(tg.sent) == 1 and tg.sent[0][1].startswith("⚠️ ÖSYM botu")
    assert seen(settings) == before

    rc, tg, _ = go(settings, broken, now=NOW.replace(hour=13))
    assert tg.sent == []  # aynı gün ikinci uyarı yok

    rc, tg, _ = go(settings, live_html[: len(live_html) // 4] + "</div>", now=NOW.replace(day=21))
    assert rc == EXIT_PARSE_ANOMALY and len(tg.sent) == 1  # %50 altı → ertesi gün yeniden uyarı

    rc, tg, _ = go(settings, live_html, now=NOW.replace(day=22))
    assert rc == EXIT_OK and [t for _, t in tg.sent] == ["✅ ÖSYM botu yeniden çalışıyor."]


def test_network_failures_alert_after_three(settings, live_html):
    go(settings, live_html)
    # 3. başarısızlıkta uyarı; sorun sürdükçe günde en fazla bir kez tekrar.
    for day, expect in ((21, 0), (22, 0), (23, 1), (24, 1)):
        rc, tg, _ = go(settings, {2026: FetchError("timeout")}, now=NOW.replace(day=day))
        assert rc == EXIT_OK
        assert len(tg.sent) == expect, day
    rc, tg, _ = go(settings, {2026: FetchError("timeout")}, now=NOW.replace(day=24, hour=15))
    assert tg.sent == []  # aynı gün ikinci uyarı yok
    rc, tg, _ = go(settings, live_html, now=NOW.replace(day=25))
    assert [t for _, t in tg.sent] == ["✅ ÖSYM botu yeniden çalışıyor."]


def test_dry_run_writes_nothing(settings, live_html, capsys):
    rc = run(replace(settings, bot_token="", chat_ids=[]), dry_run=True,
             fetcher=FakeFetcher({2026: live_html}), now=NOW)
    assert rc == EXIT_OK
    assert not settings.state_path.exists()


def test_dry_run_prints_what_would_be_sent(settings, live_html):
    go(settings, live_html)
    before = settings.state_path.read_text(encoding="utf-8")
    out = []
    rc = run(settings, dry_run=True, fetcher=FakeFetcher({2026: inject(live_html, NEW_OPEN)}), now=NOW,
             out=out.append)
    assert rc == EXIT_OK
    assert len(out) == 1 and "KPSS" in out[0]
    assert settings.state_path.read_text(encoding="utf-8") == before


def test_html_file_mode(settings, live_html, tmp_path):
    p = tmp_path / "page.html"
    p.write_text(inject(live_html, NEW_OPEN), encoding="utf-8")
    out = []
    assert run(settings, dry_run=True, html_files=[p], now=NOW, out=out.append) == EXIT_OK
    assert out == []  # state yok → bootstrap, sessiz


def test_bootstrap_digest_days(settings, live_html):
    s = replace(settings, bootstrap_digest_days=3)
    rc, tg, _ = go(s, live_html)
    assert len(tg.sent) == 1
    text = tg.sent[0][1]
    assert "ilk kurulum özeti" in text
    # Son 3 gün (18–20 Kasım): ALES/3 giriş belgeleri (18 Kasım) gelir; nüfus (low) ve Sayıştay (niche) gelmez.
    assert "2026-ALES/3: Sınava Giriş Belgeleri" in text
    assert "Sayıştay" not in text and "Nüfus" not in text


def test_january_fetches_previous_year_too(settings, live_html):
    jan = datetime(2027, 1, 5, 9, 0, tzinfo=timezone.utc)
    empty_2027 = '<html><body><div class="duyuru-list" id="duyuru-kartlar"></div></body></html>'
    rc, tg, f = go(settings, {2026: live_html, 2027: empty_2027}, now=jan)
    assert rc == EXIT_OK
    assert [u.rsplit("/", 1)[-1] for u in f.requested] == ["2026", "2027"]


def test_announcement_only_on_next_years_page_is_sent(settings, live_html):
    go(settings, live_html)
    early = f"<html><body>{MARKER}{NEW_OPEN}</div></body></html>"
    rc, tg, f = go(settings, {2026: live_html, 2027: early})
    assert rc == EXIT_OK and len(tg.sent) == 1
    assert [u.rsplit("/", 1)[-1] for u in f.requested] == ["2026", "2027"]
    # Ertesi gün 2026 sayfasında da görünürse tekrar gitmez.
    assert go(settings, {2026: inject(live_html, NEW_OPEN), 2027: early})[1].sent == []


def test_next_years_page_problems_do_not_break_the_run(settings, live_html):
    go(settings, live_html)
    for bad in (FetchError("HTTP 404"), "<html><body>liste yok</body></html>"):
        rc, tg, _ = go(settings, {2026: inject(live_html, NEW_OPEN), 2027: bad})
        assert rc == EXIT_OK
    d = json.loads(settings.state_path.read_text(encoding="utf-8"))
    assert list(d["last_counts"]) == ["2026"] and d["consecutive_failures"] == 0


def test_next_years_page_not_requested_before_october(settings, live_html):
    _, _, f = go(settings, live_html, now=datetime(2026, 9, 30, 9, 0, tzinfo=timezone.utc))
    assert len(f.requested) == 1
