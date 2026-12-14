import http.client
import json
import stat
import threading
import time
from http.server import ThreadingHTTPServer

import pytest

from osymbot.config import PROJECT_ROOT, Settings
from osymbot.notifier import TelegramError
from osymbot.scheduler import Scheduler
from osymbot.state import State
from osymbot.web import Panel, make_handler
from test_app import NOW, NEW_NICHE, FakeFetcher, FakeTelegram, inject
from osymbot.app import EXIT_BUSY, EXIT_OK, run
from osymbot.store import run_lock

TOKEN = "123456789:" + "A" * 35


class FakeTg:
    webhook = ""
    error = None
    sent = []

    def __init__(self, token):
        self.token = token

    def get_me(self):
        if FakeTg.error:
            raise TelegramError(FakeTg.error)
        return {"username": "deneme_bot"}

    def get_webhook_url(self):
        return FakeTg.webhook

    def get_updates(self):
        return [{"message": {"chat": {"id": 42, "type": "private", "first_name": "Ada"}}}]

    def send(self, chat, text):
        FakeTg.sent.append(chat)

    def close(self):
        pass


@pytest.fixture
def ctx(tmp_path):
    FakeTg.webhook, FakeTg.error, FakeTg.sent = "", None, []
    env = {"STATE_PATH": str(tmp_path / "state.json"), "CONFIG_DIR": str(PROJECT_ROOT / "config")}
    load = lambda: Settings.load(tmp_path / "yok", environ=env)
    runs = []
    panel = Panel(load, Scheduler(load), telegram_factory=FakeTg, runner=lambda s, **k: runs.append(k) or 0)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(panel, {"localhost", "127.0.0.1"}))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]

    def req(method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        h = {"Content-Type": "application/json", "X-Osymbot": "1"} if method == "POST" else {}
        h.update({k.replace("_", "-"): v for k, v in headers.items()})
        h = {k: v for k, v in h.items() if v}
        c.request(method, path, json.dumps(body or {}) if method == "POST" else None, h)
        r = c.getresponse()
        raw = r.read().decode()
        return r.status, raw, r

    req.load, req.panel, req.runs, req.port, req.dir = load, panel, runs, port, tmp_path
    yield req
    httpd.shutdown()
    httpd.server_close()


def setup_telegram(req):
    assert req("POST", "/api/telegram/token", {"token": TOKEN})[0] == 200
    assert req("POST", "/api/telegram/chats", {"chats": [{"id": "42", "name": "Ada"}]})[0] == 200


def test_static_pages_and_headers(ctx):
    for path in ("/", "/panel.css", "/panel.js"):
        status, body, r = ctx("GET", path)
        assert status == 200 and body
        assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert ctx("GET", "/../settings.json")[0] == 404
    assert ctx("GET", "/data/settings.json")[0] == 404


def test_full_telegram_setup_and_token_never_returned(ctx):
    setup_telegram(ctx)
    status, raw, _ = ctx("POST", "/api/telegram/discover")
    assert json.loads(raw)["chats"] == [{"id": "42", "name": "Ada"}]
    assert ctx("POST", "/api/telegram/test")[0] == 200 and FakeTg.sent == ["42"]
    status, raw, _ = ctx("GET", "/api/state")
    assert status == 200 and TOKEN not in raw and "A" * 35 not in raw
    tg = json.loads(raw)["telegram"]
    assert tg["ready"] and tg["bot_username"] == "deneme_bot"
    f = ctx.dir / "settings.json"
    assert stat.S_IMODE(f.stat().st_mode) == 0o600
    assert ctx("POST", "/api/telegram/remove")[0] == 200
    assert TOKEN not in f.read_text() and not ctx.load().telegram_ready


def test_bad_token_and_webhook_bot_rejected(ctx):
    assert ctx("POST", "/api/telegram/token", {"token": "abc"})[0] == 400
    FakeTg.error = "getMe: HTTP 401: Unauthorized"
    status, raw, _ = ctx("POST", "/api/telegram/token", {"token": TOKEN})
    assert status == 400 and "Token geçersiz" in raw
    FakeTg.error, FakeTg.webhook = None, "https://n8n.example/webhook"
    status, raw, _ = ctx("POST", "/api/telegram/token", {"token": TOKEN})
    assert status == 400 and "başka bir serviste" in raw
    assert not ctx.load().bot_token


def test_different_bot_clears_chats_same_bot_keeps(ctx):
    setup_telegram(ctx)
    ctx("POST", "/api/telegram/token", {"token": "123456789:" + "B" * 35})
    assert ctx.load().chat_ids == ["42"]
    ctx("POST", "/api/telegram/token", {"token": "987654321:" + "B" * 35})
    assert ctx.load().chat_ids == []


def test_cross_site_requests_rejected(ctx):
    p = ("POST", "/api/preferences", {"run_time": "08:00"})
    assert ctx(*p, Host="evil.example")[0] == 403              # DNS rebinding
    assert ctx("GET", "/api/state", Host="evil.example")[0] == 403
    assert ctx(*p, Origin="https://evil.example")[0] == 403
    assert ctx(*p, Origin="http://localhost:3200")[0] == 403    # aynı makinedeki başka uygulama
    assert ctx(*p, X_Osymbot="")[0] == 403
    assert ctx("POST", "/api/preferences", {}, **{"X-Osymbot": ""})[0] == 403
    assert ctx.load().run_time == "12:00"
    assert ctx(*p, Origin=f"http://127.0.0.1:{ctx.port}")[0] == 200
    assert ctx.load().run_time == "08:00"


@pytest.mark.parametrize("body", [{"run_time": "25:00"}, {"min_priority": "x"}, {"digest_threshold": 0},
                                  {"digest_threshold": True}, {"enrich": "evet"}, {"bot_token": "x"}])
def test_invalid_preferences(ctx, body):
    assert ctx("POST", "/api/preferences", body)[0] == 400


def test_preferences_merge_and_exam_override(ctx):
    ctx("POST", "/api/preferences", {"run_time": "07:30"})
    ctx("POST", "/api/preferences", {"niche_policy": "send"})
    s = ctx.load()
    assert (s.run_time, s.niche_policy) == ("07:30", "send")
    assert ctx("POST", "/api/exam", {"id": "tus", "notify": "true"})[0] == 200
    assert ctx.load().exam_notify == {"tus": "true"}
    assert ctx("POST", "/api/exam", {"id": "yok", "notify": "true"})[0] == 400
    assert ctx("POST", "/api/exam", {"id": "tus", "notify": None})[0] == 200
    assert ctx.load().exam_notify == {}


def test_run_requires_setup_then_runs(ctx):
    assert ctx("POST", "/api/run")[0] == 400
    setup_telegram(ctx)
    assert ctx("POST", "/api/run")[0] == 200
    time.sleep(0.1)
    assert ctx.runs == [{"trigger": "manual"}]


def test_health_depends_on_scheduler(ctx):
    assert ctx("GET", "/api/health")[0] == 503
    ctx.panel.scheduler.tick()
    assert ctx("GET", "/api/health")[0] == 200


def test_bad_bodies(ctx):
    c = http.client.HTTPConnection("127.0.0.1", ctx.port, timeout=5)
    c.request("POST", "/api/run", "[1]", {"Content-Type": "application/json", "X-Osymbot": "1"})
    assert c.getresponse().status == 400
    c = http.client.HTTPConnection("127.0.0.1", ctx.port, timeout=5)
    c.request("POST", "/api/run", headers={"Content-Type": "application/json", "X-Osymbot": "1", "Content-Length": "999999"})
    assert c.getresponse().status == 413


# ---- çekirdekteki yeni davranışlar ------------------------------------------

def test_exam_override_applies_to_run(settings, live_html):
    settings.exam_notify = {"tus": "true"}
    run(settings, telegram=FakeTelegram(), fetcher=FakeFetcher({2026: live_html}), now=NOW)
    tg = FakeTelegram()
    run(settings, telegram=tg, fetcher=FakeFetcher({2026: inject(live_html, NEW_NICHE)}), now=NOW)
    assert len(tg.sent) == 1


def test_lock_prevents_parallel_run(settings, live_html):
    with run_lock(settings.state_path.with_name(".run.lock")):
        assert run(settings, telegram=FakeTelegram(), fetcher=FakeFetcher({2026: live_html}), now=NOW) == EXIT_BUSY
    assert run(settings, telegram=FakeTelegram(), fetcher=FakeFetcher({2026: live_html}), now=NOW) == EXIT_OK


def test_crash_mid_send_does_not_resend(settings, live_html):
    from test_app import item
    run(settings, telegram=FakeTelegram(), fetcher=FakeFetcher({2026: live_html}), now=NOW)
    html = inject(live_html, item("/k1", "2026-KPSS/1: Tercihlerin Alınması"), item("/k2", "2026-KPSS/2: Tercihlerin Alınması"))

    class Dies(FakeTelegram):
        def send(self, chat, text):
            if self.sent:
                raise KeyboardInterrupt
            super().send(chat, text)

    first = Dies()
    with pytest.raises(KeyboardInterrupt):
        run(settings, telegram=first, fetcher=FakeFetcher({2026: html}), now=NOW)
    second = FakeTelegram()
    run(settings, telegram=second, fetcher=FakeFetcher({2026: html}), now=NOW)
    assert len(second.sent) == 1 and second.sent[0][1] != first.sent[0][1]


def test_history_and_digest_status(settings, live_html):
    settings.bootstrap_digest_days = 3
    run(settings, telegram=FakeTelegram(), fetcher=FakeFetcher({2026: live_html}), now=NOW, trigger="manual")
    st = State.load(settings.state_path)
    h = st.data["history"][-1]
    assert (h["outcome"], h["trigger"], h["fetched"]) == ("bootstrap", "manual", 481)
    assert st.seen["/2026-ales3-sinava-giris-belgeleri-erisime-acildi"]["sent"] is True


def test_calendar_in_snapshot_and_reminder_setting(ctx):
    setup_telegram(ctx)
    st = State.load(ctx.load().state_path)
    row = {"pre": [], "late": [], "exam": ["2999-03-01"]}
    st.data["calendar"] = {"fetched_utc": "2026-12-14T10:00:00Z", "rows": {
        "A": {"name": "2999-KPSS", "apply": ["2999-01-04", "2999-01-07"], **row},
        "B": {"name": "2999-TUS", "apply": ["2999-01-02", "2999-01-07"], **row},
        "C": {"name": "2020-KPSS", "apply": ["2020-01-02", "2020-01-07"], **row}}}
    st.save()
    cal = json.loads(ctx("GET", "/api/state")[1])["calendar"]
    assert [(r["name"], r["on"]) for r in cal["rows"]] == [("2999-TUS", False), ("2999-KPSS", True)]
    assert cal["rows"][1]["apply"] == "04.01.2999 – 07.01.2999" and cal["rows"][1]["exam_date"] == "01.03.2999"
    assert ctx.load().reminders is True
    assert ctx("POST", "/api/preferences", {"reminders": False})[0] == 200 and ctx.load().reminders is False
    assert ctx("POST", "/api/preferences", {"reminders": "evet"})[0] == 400
