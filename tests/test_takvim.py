"""Sınav takvimi: ayrıştırma, hatırlatma zamanı, tarih değişikliği, gönderim."""

import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from conftest import FIXTURES
from osymbot.app import EXIT_OK, EXIT_TELEGRAM, run
from osymbot.fetcher import Blocked, FetchError
from osymbot.parser import ParseAnomaly
from osymbot.takvim import due_reminders, find_changes, fmt_span, parse_calendar, parse_span, phase
from test_app import FakeFetcher, FakeTelegram

HTML = (FIXTURES / "takvim_20261214.html").read_text(encoding="utf-8")


def at(y, m, d, h=10):
    return datetime(y, m, d, h, 0, tzinfo=timezone.utc)  # 10:00 UTC = 13:00 İstanbul


def local(y, m, d, h=13):
    return datetime(y, m, d, h, 0)


@pytest.fixture
def go(settings, live_html):
    """Duyuruları görülmüş (kurulum tamam) bir botla tek kontrol."""
    def _go(now, cal=HTML, tg=None, s=settings, pages=None, **kw):
        tg = tg or FakeTelegram()
        f = FakeFetcher(pages or {y: live_html for y in (2026, 2027)} | {"takvim": cal})
        rc = run(s, telegram=tg, fetcher=f, now=now, **kw)
        return rc, [t for _, t in tg.sent], f
    rc, sent, f = _go(at(2026, 12, 14))
    assert rc == EXIT_OK and sent == [] and f.calendar_requests == 1  # ilk kurulum sessiz
    return _go


def saved(settings):
    return json.loads(settings.state_path.read_text(encoding="utf-8"))


# ---- ayrıştırma -------------------------------------------------------------

def test_parse_real_calendar():
    rows = parse_calendar(HTML)
    assert len(rows) == 59 and all(r["apply"] and r["exam"] for r in rows.values())
    msu = rows["2027-MSÜ"]
    assert msu["apply"] == ["2027-01-13", "2027-02-10"]
    assert msu["late"] == ["2027-02-16T10:00", "2027-02-16T23:59"]
    assert msu["pre"] == [] and msu["exam"] == ["2027-03-20"]


def test_every_calendar_exam_is_classified(classifier):
    assert [r["name"] for r in parse_calendar(HTML).values() if classifier.classify_exam(r["name"]) is None] == []


def test_parse_span_edge_cases():
    assert parse_span("-") == [] and parse_span("31.02.2027") == []
    assert parse_span("04.01.2027") == ["2027-01-04"]
    assert parse_span("10.01.2027 05.01.2027") == ["2027-01-10"]  # bitiş başlangıçtan önce: bitişe güvenme
    assert fmt_span(["2027-02-16T10:00", "2027-02-16T23:59"]) == "16.02.2027 10:00–23:59"


@pytest.mark.parametrize("html", ["<html></html>", '<table><tbody id="stTakvimListBody"></tbody></table>',
                                  HTML.replace('data-label="Başvuru Tarihi"', 'data-label="X"')])
def test_changed_layout_is_detected(html):
    with pytest.raises(ParseAnomaly):
        parse_calendar(html)


# ---- zamanlama --------------------------------------------------------------

@pytest.mark.parametrize("day,expected", [
    (2, None), (3, "open"), (4, "open"), (5, "open"), (6, "last"), (7, "last"), (8, None)])
def test_phase_by_day(day, expected):
    assert phase(["2027-01-04", "2027-01-07"], local(2027, 1, day)) == expected


def test_phase_edge_cases():
    assert phase([], local(2027, 1, 3)) is None
    assert phase(["2027-01-04"], local(2027, 1, 4)) == "open" and phase(["2027-01-04"], local(2027, 1, 5)) is None
    assert phase(["2027-01-04", "2027-01-04"], local(2027, 1, 3)) == "open"  # tek günlük: önce "yarın başlıyor"
    assert phase(["2027-01-04T10:00", "2027-01-07T12:00"], local(2027, 1, 7)) is None  # saat geçti
    assert phase(["2027-01-04T10:00", "2027-01-07T23:59"], local(2027, 1, 7)) == "last"


def test_sessions_are_grouped(classifier, settings):
    texts = [t for _, t in due_reminders(parse_calendar(HTML), local(2027, 2, 3), classifier, settings)]
    yks = [t for t in texts if "YKS (TYT" in t]
    assert len(yks) == 1 and yks[0].splitlines() == [
        "⏰ <b>YKS (TYT/AYT/YDT)</b> — başvurular yarın başlıyor",
        "• 2027-YKS 1. Oturum (TYT) (sınav: 19.06.2027)",
        "• 2027-YKS 2. Oturum (AYT) (sınav: 20.06.2027)",
        "• 2027-YKS 3. Oturum (YDT) (sınav: 20.06.2027)",
        "📝 Başvuru: 04.02.2027 – 02.03.2027",
        "🕓 Geç başvuru: 16.03.2027 10:00 – 18.03.2027 23:59"]
    assert not any("TUS" in t for t in texts)  # kapalı sınav


def test_pre_application_is_reminded(classifier, settings):
    s = replace(settings, niche_policy="send")
    texts = [t for _, t in due_reminders(parse_calendar(HTML), local(2027, 1, 12), classifier, s)]
    assert any("ön başvurular yarın başlıyor" in t and "2027-DGUY" in t for t in texts)


# ---- uçtan uca --------------------------------------------------------------

def test_open_and_last_day_reminders_once_each(go):
    assert go(at(2027, 1, 2))[1] == []
    rc, sent, _ = go(at(2027, 1, 3))
    assert rc == EXIT_OK and len(sent) == 1
    assert "başvurular yarın başlıyor" in sent[0] and "e-YDS 2027/1 İngilizce" in sent[0]
    assert sent[0].endswith("🔗 https://osym.gov.tr/Sayfa/SinavTakvimi")
    assert go(at(2027, 1, 3, 15))[1] == [] and go(at(2027, 1, 4))[1] == []
    sent = go(at(2027, 1, 6))[1]
    assert any("başvuru için yarın son gün" in t and "e-YDS 2027/1" in t for t in sent)
    assert not any("e-YDS 2027/1 " in t for t in go(at(2027, 1, 7))[1])


def test_missed_day_is_caught_up(go):
    sent = go(at(2027, 1, 16))[1]  # bilgisayar 13 Ocak'tan beri kapalıydı
    assert len(sent) == 1 and "MSÜ" in sent[0] and "başvurular sürüyor" in sent[0]


def test_every_enabled_exam_gets_both_reminders_over_the_year(go, classifier, settings):
    """2027 boyunca her gün çalışan bot: açık sınavların hepsi için tam bir açılış ve bir son gün mesajı."""
    rows = parse_calendar(HTML)
    expected = {f"{k}|apply|{ph}|{r['apply'][i][:10]}" for k, r in rows.items()
                if classifier.classify_exam(r["name"]).audience == "open"
                for ph, i in (("open", 0), ("last", 1))}
    got, now = [], local(2026, 12, 15)
    while now < local(2028, 1, 1):
        for ids, text in due_reminders(rows, now, classifier, settings):
            for i in ids:
                if i not in got:
                    got.append(i)
                    assert "yarın" in text  # her hatırlatma tam bir gün önce
        now += timedelta(days=1)
    assert set(got) == expected and len(expected) > 50


@pytest.mark.parametrize("exc", [FetchError("timeout"), Blocked("HTTP 403")])
def test_reminder_sent_even_if_site_is_unreachable(go, exc):
    _, sent, f = go(at(2027, 1, 3), pages={2026: exc, 2027: exc, "takvim": exc})
    assert len(sent) == 1 and "yarın başlıyor" in sent[0]
    assert f.calendar_requests == 0  # ulaşılamayan siteye ek istek yok


def test_telegram_failure_is_retried(go, settings):
    rc, sent, _ = go(at(2027, 1, 3), tg=FakeTelegram(fail_chats={"111"}))
    assert rc == EXIT_TELEGRAM and saved(settings)["history"][-1]["outcome"] == "telegram"
    rc, sent, _ = go(at(2027, 1, 3, 11))
    assert rc == EXIT_OK and len(sent) == 1 and saved(settings)["history"][-1]["reminders"] == 1


def test_only_missing_chat_gets_it_later(go, settings):
    s = replace(settings, chat_ids=["111", "222"])
    tg = FakeTelegram(fail_chats={"222"})
    go(at(2027, 1, 3), tg=tg, s=s)
    assert [c for c, _ in tg.sent] == ["111"]
    tg = FakeTelegram()
    go(at(2027, 1, 3, 11), tg=tg, s=s)
    assert [c for c, _ in tg.sent] == ["222"]


def test_date_change_is_reported_and_reminder_follows(go):
    moved = HTML.replace("04.02.2027<br>02.03.2027", "08.02.2027<br>05.03.2027")
    assert moved != HTML
    rc, sent, _ = go(at(2026, 12, 20), cal=moved)
    assert len(sent) == 1 and sent[0].count("🔄") == 1  # üç oturum tek bildirim
    assert "Başvuru: <s>04.02.2027 – 02.03.2027</s> → <b>08.02.2027 – 05.03.2027</b>" in sent[0]
    assert go(at(2026, 12, 21), cal=moved)[1] == []
    assert not any("YKS" in t for t in go(at(2027, 2, 3), cal=moved)[1])
    assert any("YKS" in t and "yarın başlıyor" in t for t in go(at(2027, 2, 7), cal=moved)[1])


def test_change_is_not_lost_when_telegram_is_down(go):
    moved = HTML.replace("04.02.2027<br>02.03.2027", "08.02.2027<br>05.03.2027")
    go(at(2026, 12, 20), cal=moved, tg=FakeTelegram(fail_chats={"111"}))
    assert "🔄" in go(at(2026, 12, 20, 11), cal=moved)[1][0]


def test_changes_ignored_for_disabled_past_and_hour_only(classifier, settings):
    old = parse_calendar(HTML)

    def diff(name, today=date(2026, 12, 20), **values):
        return find_changes(old, {**old, name: {**old[name], **values}}, today, classifier, settings)
    assert diff("2027-TUS 1. DÖNEM", apply=["2027-03-01", "2027-03-05"]) == []
    assert diff("2027-MSÜ", apply=["2027-01-13T10:30", "2027-02-10T23:59"]) == []
    assert diff("2027-MSÜ", today=date(2027, 4, 1), apply=["2027-01-14", "2027-02-10"]) == []
    assert len(diff("2027-MSÜ", exam=["2027-03-21"])) == 1


def test_removed_and_renamed_rows(classifier, settings):
    old = parse_calendar(HTML)
    new = {k: v for k, v in old.items() if k != "2027-MSÜ"}
    out = find_changes(old, new, date(2026, 12, 20), classifier, settings)
    assert len(out) == 1 and "çıkarıldı" in out[0] and "MSÜ" in out[0]
    new["2027-MSÜ SINAVI"] = {**old["2027-MSÜ"], "name": "2027-MSÜ Sınavı"}
    assert find_changes(old, new, date(2026, 12, 20), classifier, settings) == []


def test_broken_calendar_keeps_old_one_and_warns_once(go, settings):
    for hour in (11, 12, 13):  # aynı gün içindeki tekrarlar tek sayılır
        assert go(at(2026, 12, 15, hour), cal="<html>bakım</html>")[1] == []
    sent = [go(at(2026, 12, d), cal="<html>bakım</html>") for d in (15, 16, 17, 18)]
    assert [rc for rc, *_ in sent] == [EXIT_OK] * 4  # duyuru kontrolü etkilenmez
    assert [len(t) for _, t, _ in sent] == [0, 0, 1, 0] and "takvimi 3 gündür" in sent[2][1][0]
    assert len(saved(settings)["calendar"]["rows"]) == 59
    go(at(2026, 12, 19))
    assert saved(settings)["calendar"]["failures"] == 0


def test_half_empty_calendar_is_rejected(go, settings):
    cut = HTML[: len(HTML) // 3]
    assert go(at(2026, 12, 15), cal=cut)[1] == []  # "çıkarıldı" yağmuru yok
    assert len(saved(settings)["calendar"]["rows"]) == 59


def test_disabled_by_setting(go, settings):
    rc, sent, f = go(at(2027, 1, 3), s=replace(settings, reminders=False))
    assert rc == EXIT_OK and sent == [] and f.calendar_requests == 0


def test_dry_run_prints_but_does_not_save(go, settings):
    before, out = settings.state_path.read_text(encoding="utf-8"), []
    go(at(2027, 1, 3), dry_run=True, out=out.append)
    assert len(out) == 1 and "yarın başlıyor" in out[0]
    assert settings.state_path.read_text(encoding="utf-8") == before


def test_unexpected_error_does_not_lose_the_run(go, settings, monkeypatch):
    monkeypatch.setattr("osymbot.app.run_calendar", lambda *a, **k: 1 / 0)
    assert go(at(2027, 1, 3))[0] == EXIT_OK
    assert saved(settings)["history"][-1]["outcome"] == "ok"
