"""HTTP: robots.txt, alan adı kısıtı, yeniden deneme, koşullu istek."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

log = logging.getLogger(__name__)

# Bu alt alan adlarına asla istek atılmaz (kimlik doğrulama / kişisel veri içerir).
FORBIDDEN_HOST_PREFIXES = ("ais.", "sonuc.", "ykssonuc.", "odeme.", "sanalpos.", "gis.")
ALLOWED_HOSTS = ("osym.gov.tr", "www.osym.gov.tr")

BACKOFF_SECONDS = (2, 4, 8)
MIN_INTERVAL = 1.0
ROBOTS_TTL = timedelta(days=1)
BLOCK_MARKERS = ("captcha", "access denied", "erişim engellendi", "request rejected")


class FetchError(Exception):
    """Geçici ağ hatası (zaman aşımı, bağlantı, 5xx)."""


class Blocked(FetchError):
    """403/429, boş gövde ya da captcha/engel sayfası."""


class Disallowed(Exception):
    """robots.txt ya da alan adı kısıtı bu URL'yi yasaklıyor."""


@dataclass
class Page:
    url: str
    status: int  # 200 veya 304
    text: str
    etag: str | None = None
    last_modified: str | None = None

    @property
    def not_modified(self) -> bool:
        return self.status == 304


def check_host(url: str) -> None:
    host = (urlsplit(url).hostname or "").lower()
    if host.startswith(FORBIDDEN_HOST_PREFIXES) or host not in ALLOWED_HOSTS:
        raise Disallowed(f"izin verilmeyen alan adı: {host}")


class Fetcher:
    def __init__(self, base_url: str, user_agent: str, client: httpx.Client | None = None,
                 sleep=time.sleep, monotonic=time.monotonic):
        check_host(base_url)
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request: float | None = None
        self._robots: RobotFileParser | None = None
        self.client = client or httpx.Client(
            headers={
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "tr-TR,tr;q=0.9",
            },
            timeout=httpx.Timeout(30.0, connect=10.0),
            follow_redirects=True,
        )

    # ---- robots.txt -------------------------------------------------------
    def load_robots(self, cache: dict | None) -> dict:
        """robots.txt'i yükle (günde bir kez çeker). Güncel önbellek kaydını döndürür.

        cache: {"fetched_utc": iso, "text": str | None}; text None = robots.txt yok (her şey serbest).
        """
        now = datetime.now(timezone.utc)
        if cache and cache.get("fetched_utc"):
            fetched = datetime.fromisoformat(cache["fetched_utc"].replace("Z", "+00:00"))
            if now - fetched < ROBOTS_TTL:
                self._set_robots(cache.get("text"))
                return cache
        url = f"{self.base_url}/robots.txt"
        resp = self._request(url, {})
        ctype = resp.headers.get("content-type", "").lower()
        text: str | None
        if resp.status_code == 200 and "text/plain" in ctype:
            text = resp.text
        elif resp.status_code == 200 or 400 <= resp.status_code < 500:
            # ÖSYM robots.txt'i ana sayfaya yönlendiriyor (HTML döner) → robots.txt yok sayılır.
            text = None
        else:
            raise FetchError(f"robots.txt alınamadı: HTTP {resp.status_code}")
        self._set_robots(text)
        return {"fetched_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "text": text}

    def _set_robots(self, text: str | None) -> None:
        rp = RobotFileParser()
        rp.parse((text or "").splitlines())
        self._robots = rp

    def allowed(self, url: str) -> bool:
        if self._robots is None:
            return True
        return self._robots.can_fetch(self.user_agent, url)

    # ---- sayfa çekme ------------------------------------------------------
    def fetch(self, url: str, etag: str | None = None, last_modified: str | None = None) -> Page:
        check_host(url)
        if not self.allowed(url):
            log.warning("robots.txt bu URL'yi yasaklıyor, atlanıyor: %s", url)
            raise Disallowed(url)
        headers = {}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        resp = self._request(url, headers)
        if resp.status_code == 304:
            return Page(url, 304, "", etag, last_modified)
        if resp.status_code in (403, 429):
            raise Blocked(f"HTTP {resp.status_code}: {url}")
        if 400 <= resp.status_code < 500:
            raise FetchError(f"HTTP {resp.status_code}: {url}")
        if resp.encoding is None or resp.charset_encoding is None:
            resp.encoding = "utf-8"
        text = resp.text
        if not text.strip():
            raise Blocked(f"boş gövde: {url}")
        head = text[:5000].lower()
        if "duyuru" not in head and any(m in head for m in BLOCK_MARKERS):
            raise Blocked(f"engel/captcha sayfası: {url}")
        return Page(url, resp.status_code, text,
                    resp.headers.get("etag"), resp.headers.get("last-modified"))

    def _throttle(self) -> None:
        if self._last_request is not None:
            wait = MIN_INTERVAL - (self._monotonic() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._monotonic()

    def _request(self, url: str, headers: dict) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(len(BACKOFF_SECONDS) + 1):
            if attempt:
                delay = BACKOFF_SECONDS[attempt - 1]
                log.info("yeniden deneniyor (%d/%d), %ds sonra: %s", attempt, len(BACKOFF_SECONDS), delay, url)
                self._sleep(delay)
            self._throttle()
            try:
                resp = self.client.get(url, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc
                continue
            if resp.status_code >= 500:
                last_exc = FetchError(f"HTTP {resp.status_code}: {url}")
                continue
            return resp
        raise FetchError(f"{url} alınamadı: {last_exc}") from last_exc

    def close(self) -> None:
        self.client.close()
