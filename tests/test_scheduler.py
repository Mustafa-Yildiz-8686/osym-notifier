from dataclasses import replace
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from osymbot.scheduler import Scheduler, decide_run, last_slot, next_slot
from osymbot.state import State, utc_now_iso

TZ = ZoneInfo("Europe/Istanbul")
NOON = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)  # 12:00 İstanbul
BOOT = NOON - timedelta(hours=1)


def st(tmp_path, *history, bootstrapped=True):
    s = State(tmp_path / "state.json")
    s.data["bootstrapped"] = bootstrapped
    s.data["history"] = [{"utc": utc_now_iso(t), "outcome": o} for t, o in history]
    return s


def test_slots():
    assert last_slot(NOON, "12:00", TZ) == NOON
    assert last_slot(NOON - timedelta(seconds=1), "12:00", TZ) == NOON - timedelta(days=1)
    assert next_slot(NOON, "12:00", TZ) == NOON + timedelta(days=1)
    assert next_slot(BOOT, "12:00", TZ) == NOON


def test_not_configured_never_runs(tmp_path, settings):
    assert decide_run(st(tmp_path), replace(settings, chat_ids=[]), NOON, BOOT) == (False, False)


def test_runs_once_per_slot(tmp_path, settings):
    ok_yesterday = (NOON - timedelta(days=1), "ok")
    assert decide_run(st(tmp_path, ok_yesterday), settings, NOON - timedelta(minutes=1), BOOT) == (False, False)
    assert decide_run(st(tmp_path, ok_yesterday), settings, NOON, BOOT) == (True, False)
    assert decide_run(st(tmp_path, ok_yesterday, (NOON, "ok")), settings, NOON + timedelta(hours=5), BOOT) == (False, False)


def test_missed_slot_caught_up_after_boot(tmp_path, settings):
    # Dün ve önceki gün 12:00'de kapalıydı; bugün 09:00'da açıldı.
    now = NOON - timedelta(hours=3)
    assert decide_run(st(tmp_path, (NOON - timedelta(days=3), "ok")), settings, now, now) == (True, False)


def test_first_run_waits_for_user_until_next_slot(tmp_path, settings):
    s = st(tmp_path, bootstrapped=False)
    assert decide_run(s, settings, BOOT, BOOT) == (False, False)
    assert decide_run(s, settings, NOON, BOOT) == (True, False)


@pytest.mark.parametrize("outcome", ["blocked", "anomaly"])
def test_no_retry_when_pointless(tmp_path, settings, outcome):
    assert decide_run(st(tmp_path, (NOON, outcome)), settings, NOON + timedelta(hours=3), BOOT) == (False, False)


@pytest.mark.parametrize("outcome", ["network", "telegram"])
def test_retries_are_spaced_and_limited(tmp_path, settings, outcome):
    h = [(NOON, outcome)]
    assert decide_run(st(tmp_path, *h), settings, NOON + timedelta(minutes=9), BOOT) == (False, True)
    assert decide_run(st(tmp_path, *h), settings, NOON + timedelta(minutes=10), BOOT) == (True, True)
    h = [(NOON + timedelta(minutes=m), outcome) for m in (0, 10, 40, 100)]
    assert decide_run(st(tmp_path, *h), settings, NOON + timedelta(hours=9), BOOT) == (False, False)


def test_unexpected_error_backs_off_and_thread_survives(settings):
    State(settings.state_path, {"bootstrapped": True}).save()
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("x")

    sch = Scheduler(lambda: settings, runner=boom, wake_grace=timedelta(0))
    assert sch.tick(NOON) is False and sch.last_error == "RuntimeError: x"
    sch.tick(NOON + timedelta(minutes=5))
    assert len(calls) == 1
    sch.tick(NOON + timedelta(hours=1))
    assert len(calls) == 2


def test_waits_for_network_after_start_and_wake(settings):
    State(settings.state_path, {"bootstrapped": True}).save()
    calls = []
    sch = Scheduler(lambda: settings, runner=lambda *a, **k: calls.append(k) or 0)
    assert sch.tick(NOON) is False  # yeni açıldı: ağ hazır olsun diye bekle
    assert sch.tick(NOON + timedelta(minutes=1)) is False
    assert sch.tick(NOON + timedelta(minutes=2)) is True and len(calls) == 1
    # uykudan uyanma (tick'ler arasında uzun boşluk) → yine kısa bekleme
    later = NOON + timedelta(days=1, hours=3)
    assert sch.tick(later) is False
    assert sch.tick(later + timedelta(minutes=2)) is True and len(calls) == 2
