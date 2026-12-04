import json
import logging
from datetime import date

import httpx
import pytest

from osymbot.__main__ import setup_logging
from osymbot.classify import OTHER_EVENT
from osymbot.decide import Decision
from osymbot.notifier import MAX_LEN, Telegram, TelegramError, format_digest, format_single
from osymbot.parser import Announcement

TOKEN = "123456:SECRET-TOKEN-abc"


def mk(title="Başlık <b>&", url="https://osym.gov.tr/x", unknown=False):
    a = Announcement(url=url, title=title, published=date(2026, 11, 19), raw_date_text="19 Kasım 2026", year=2026)
    return Decision(a, None if unknown else object(), OTHER_EVENT,
                    "❓ Sınıflandırılamadı" if unknown else "KPSS <x>", True, "")


def tg_with(handler):
    calls = []

    def wrapped(request):
        calls.append(request)
        return handler(request, len(calls))

    client = httpx.Client(transport=httpx.MockTransport(wrapped))
    return Telegram(TOKEN, client=client, sleep=lambda s: None), calls


def test_single_message_escapes_html():
    text = format_single(mk())
    assert "Başlık &lt;b&gt;&amp;" in text
    assert "<b>KPSS &lt;x&gt;</b>" in text
    assert "📅 19.11.2026" in text and "🔗 https://osym.gov.tr/x" in text
    assert "config/exams.yaml" not in text
    assert "config/exams.yaml" in format_single(mk(unknown=True))


def test_digest_respects_item_and_length_limits():
    ds = [mk(title="Uzun başlık " * 30, url=f"https://osym.gov.tr/{i}") for i in range(40)]
    msgs = format_digest(ds, max_items=8)
    assert len(msgs) >= 5
    assert all(len(m) <= MAX_LEN for m in msgs)
    assert all(m.count("\n   https://") <= 8 for m in msgs)
    assert msgs[0].startswith("📬 <b>40 yeni ÖSYM duyurusu</b> (1/")
    # Hiçbir kayıt kaybolmadı.
    assert sum(m.count("\n   https://") for m in msgs) == 40

    huge = [mk(title="x" * 140, url="https://osym.gov.tr/" + "y" * 200 + str(i)) for i in range(30)]
    assert all(len(m) <= MAX_LEN for m in format_digest(huge, max_items=100))


def test_send_payload():
    tg, calls = tg_with(lambda r, n: httpx.Response(200, json={"ok": True, "result": {}}))
    tg.send("111", "merhaba")
    body = json.loads(calls[0].content)
    assert body == {"chat_id": "111", "text": "merhaba", "parse_mode": "HTML",
                    "link_preview_options": {"is_disabled": True}}
    assert calls[0].url.path == f"/bot{TOKEN}/sendMessage"


def test_429_retry_after_then_success():
    sleeps = []

    def handler(r, n):
        if n < 3:
            return httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 7}})
        return httpx.Response(200, json={"ok": True})

    tg, calls = tg_with(handler)
    tg._sleep = sleeps.append
    tg.send("1", "x")
    assert len(calls) == 3
    assert sleeps.count(7) == 2


def test_429_gives_up_after_3():
    tg, calls = tg_with(lambda r, n: httpx.Response(429, json={"ok": False, "parameters": {"retry_after": 1}}))
    with pytest.raises(TelegramError):
        tg.send("1", "x")
    assert len(calls) == 3


def test_permanent_error_no_retry_and_token_not_in_error():
    tg, calls = tg_with(lambda r, n: httpx.Response(400, json={"ok": False, "description": f"bad {TOKEN}"}))
    with pytest.raises(TelegramError) as ei:
        tg.send("1", "x")
    assert len(calls) == 1
    assert TOKEN not in str(ei.value)


def test_token_never_logged(settings, caplog, capsys):
    setup_logging(settings)
    # httpx'in kendi INFO logu (URL'de token var) bastırılmış olmalı.
    tg, _ = tg_with(lambda r, n: httpx.Response(500, json={"ok": False}))
    with pytest.raises(TelegramError):
        tg.send("1", "x")
    logging.getLogger("osymbot.test").warning("token sızdı mı? %s", TOKEN)
    err = capsys.readouterr().err
    assert TOKEN not in err
    assert "***" in err


def test_runtime_token_redacted_even_in_traceback(settings, capsys):
    setup_logging(settings)
    other = "987654321:" + "Z" * 35  # panelden sonradan girilmiş token
    try:
        raise RuntimeError(f"url bot{other}/x")
    except RuntimeError:
        logging.getLogger("osymbot.test").exception("hata")
    assert other not in capsys.readouterr().err
