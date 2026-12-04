import httpx
import pytest

from osymbot.fetcher import Blocked, Disallowed, FetchError, Fetcher

BASE = "https://osym.gov.tr"
LIST_HTML = "<html><body><div id='duyuru-kartlar'>duyuru</div></body></html>"


def make(handler):
    calls, sleeps = [], []

    def wrapped(request):
        calls.append(request)
        return handler(request, len(calls))

    client = httpx.Client(transport=httpx.MockTransport(wrapped), follow_redirects=True)
    f = Fetcher(BASE, "test-agent", client=client, sleep=sleeps.append, monotonic=lambda: 0.0)
    return f, calls, sleeps


def test_retry_on_5xx_with_backoff():
    f, calls, sleeps = make(lambda r, n: httpx.Response(503) if n < 3 else httpx.Response(200, text=LIST_HTML))
    page = f.fetch(f"{BASE}/Duyurular/Index/2026")
    assert page.status == 200 and len(calls) == 3
    assert 2 in sleeps and 4 in sleeps


def test_gives_up_after_retries():
    f, calls, _ = make(lambda r, n: httpx.Response(500))
    with pytest.raises(FetchError):
        f.fetch(f"{BASE}/Duyurular/Index/2026")
    assert len(calls) == 4  # ilk deneme + 3 yeniden deneme (2, 4, 8 sn)


def test_timeout_retried():
    def h(r, n):
        if n == 1:
            raise httpx.ConnectTimeout("t")
        return httpx.Response(200, text=LIST_HTML)
    f, calls, _ = make(h)
    assert f.fetch(f"{BASE}/x").status == 200


def test_4xx_not_retried_and_403_is_blocked():
    f, calls, _ = make(lambda r, n: httpx.Response(403))
    with pytest.raises(Blocked):
        f.fetch(f"{BASE}/x")
    assert len(calls) == 1
    f, calls, _ = make(lambda r, n: httpx.Response(404))
    with pytest.raises(FetchError):
        f.fetch(f"{BASE}/x")
    assert len(calls) == 1


def test_empty_body_is_blocked():
    f, _, _ = make(lambda r, n: httpx.Response(200, text="   "))
    with pytest.raises(Blocked):
        f.fetch(f"{BASE}/x")


def test_conditional_request_and_304():
    def h(r, n):
        assert r.headers["If-None-Match"] == '"abc"'
        assert r.headers["If-Modified-Since"] == "Wed, 18 Nov 2026 10:00:00 GMT"
        return httpx.Response(304)
    f, _, _ = make(h)
    page = f.fetch(f"{BASE}/x", '"abc"', "Wed, 18 Nov 2026 10:00:00 GMT")
    assert page.not_modified


def test_forbidden_hosts():
    f, calls, _ = make(lambda r, n: httpx.Response(200, text=LIST_HTML))
    for url in ("https://ais.osym.gov.tr/", "https://sonuc.osym.gov.tr/x", "https://example.com/"):
        with pytest.raises(Disallowed):
            f.fetch(url)
    assert calls == []
    with pytest.raises(Disallowed):
        Fetcher("https://ais.osym.gov.tr", "ua")


def test_robots_disallow_respected():
    def h(r, n):
        if r.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /Gizli\n",
                                  headers={"content-type": "text/plain"})
        return httpx.Response(200, text=LIST_HTML)
    f, calls, _ = make(h)
    cache = f.load_robots(None)
    assert cache["text"].startswith("User-agent")
    with pytest.raises(Disallowed):
        f.fetch(f"{BASE}/Gizli/sayfa")
    assert f.fetch(f"{BASE}/Duyurular/Index/2026").status == 200
    # Önbellek taze → robots.txt tekrar çekilmez.
    n = len(calls)
    f.load_robots(cache)
    assert len(calls) == n


def test_robots_redirect_to_html_means_no_robots():
    # Gerçek ÖSYM davranışı: /robots.txt → 302 /Home/Index (HTML).
    def h(r, n):
        if r.url.path == "/robots.txt":
            return httpx.Response(302, headers={"location": "/Home/Index"})
        return httpx.Response(200, text="<html>ana sayfa</html>", headers={"content-type": "text/html"})
    f, _, _ = make(h)
    assert f.load_robots(None)["text"] is None
    assert f.allowed(f"{BASE}/Duyurular/Index/2026")


def test_min_interval_between_requests():
    clock = [0.0]
    sleeps = []
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=LIST_HTML)))
    f = Fetcher(BASE, "ua", client=client, sleep=sleeps.append, monotonic=lambda: clock[0])
    f.fetch(f"{BASE}/a")
    clock[0] = 0.3
    f.fetch(f"{BASE}/b")
    assert sleeps and abs(sleeps[0] - 0.7) < 1e-9
