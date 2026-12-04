import json
from datetime import date, datetime, timedelta, timezone

from osymbot.parser import Announcement
from osymbot.state import State


def ann(url, title="2026-ALES/3: Sonuçları Açıklandı", published=date(2026, 6, 25)):
    return Announcement(url=url, title=title, published=published, raw_date_text="", year=2026)


def test_secondary_key_catches_second_url_format(tmp_path):
    st = State(tmp_path / "s.json")
    st.mark(ann("https://osym.gov.tr/TR,34136/2026-sts-ogretmenlik-sinav-sonuclari-aciklandi-25062026.html"),
            sent=True, sent_to=["1"])
    other = ann("https://osym.gov.tr/2026sts-ogretmenlik-sinav-sonuclari-aciklandi")
    assert not st.is_new(other)
    # Kaydedip yeniden yükleyince de geçerli.
    st.save()
    assert not State.load(tmp_path / "s.json").is_new(other)
    # Farklı tarih → farklı duyuru.
    assert st.is_new(ann("https://osym.gov.tr/baska", published=date(2026, 6, 26)))


def test_primary_key_case_and_trailing_slash(tmp_path):
    st = State(tmp_path / "s.json")
    st.mark(ann("https://osym.gov.tr/Foo-Bar"), sent=False)
    assert not st.is_new(ann("https://osym.gov.tr/foo-bar/", title="başka başlık"))


def test_atomic_save_leaves_no_tmp_and_valid_json(tmp_path):
    p = tmp_path / "data" / "state.json"
    st = State(p)
    st.mark(ann("https://osym.gov.tr/a"), sent=True, sent_to=["1"])
    st.save()
    st.save()
    assert json.loads(p.read_text(encoding="utf-8"))["seen"]["/a"]["sent"] is True
    assert [f.name for f in p.parent.iterdir()] == ["state.json"]


def test_pending_roundtrip(tmp_path):
    st = State(tmp_path / "s.json")
    st.mark(ann("https://osym.gov.tr/a"), sent=False, sent_to=["1"], pending=True)
    st.save()
    pend = State.load(tmp_path / "s.json").pending()
    assert len(pend) == 1
    a, entry = pend[0]
    assert a.url == "https://osym.gov.tr/a" and a.published == date(2026, 6, 25)
    assert entry["sent_to"] == ["1"]


def test_prune_old_entries(tmp_path):
    st = State(tmp_path / "s.json")
    now = datetime(2026, 11, 19, tzinfo=timezone.utc)
    st.mark(ann("https://osym.gov.tr/old", title="eski"), sent=True, now=now - timedelta(days=401))
    st.mark(ann("https://osym.gov.tr/new", title="yeni"), sent=True, now=now - timedelta(days=10))
    st.mark(ann("https://osym.gov.tr/pend", title="bekleyen"), sent=False, pending=True, now=now - timedelta(days=500))
    assert st.prune(now) == 1
    assert set(st.seen) == {"/new", "/pend"}
