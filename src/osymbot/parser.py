"""ÖSYM duyuru listesi HTML'i → Announcement listesi.

Gerçek yapı (19.11.2026'da doğrulandı):

    <div class="duyuru-list" id="duyuru-kartlar">
      <a class="duyuru-list-item" href="/2026-ales3-..." title="..." data-search-text="... 18.11.2026 18 Kasım 2026">
        <div class="duyuru-list-date">
          <span class="duyuru-list-day">18</span>
          <span class="duyuru-list-my">Kasım 2026</span>
        </div>
        <div class="duyuru-list-body"><span class="duyuru-list-title">2026-ALES/3: ...</span></div>
      </a>
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from urllib.parse import urljoin, urlsplit, urlunsplit

from selectolax.lexbor import LexborHTMLParser as HTMLParser

log = logging.getLogger(__name__)

TR_MONTHS = {
    "ocak": 1, "şubat": 2, "mart": 3, "nisan": 4, "mayıs": 5, "haziran": 6,
    "temmuz": 7, "ağustos": 8, "eylül": 9, "ekim": 10, "kasım": 11, "aralık": 12,
}

_WS = re.compile(r"\s+")
_TR_DATE = re.compile(r"(\d{1,2})\s+([^\W\d_]+)\s+(\d{4})")
_NUM_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")


MIN_PREVIOUS = 20


class ParseAnomaly(Exception):
    """Sayfa yapısı değişmiş / beklenenden çok az kayıt."""


@dataclass(frozen=True)
class Announcement:
    url: str
    title: str
    published: date | None
    raw_date_text: str
    year: int


def clean_ws(s: str) -> str:
    return _WS.sub(" ", s.replace("\xa0", " ")).strip()


def tr_lower(s: str) -> str:
    return s.replace("I", "ı").replace("İ", "i").lower()


def parse_tr_date(text: str) -> date | None:
    """'18 Kasım 2026' ya da '18.11.2026' → date."""
    text = clean_ws(text)
    m = _TR_DATE.search(text)
    if m:
        month = TR_MONTHS.get(tr_lower(m.group(2)))
        if month:
            try:
                return date(int(m.group(3)), month, int(m.group(1)))
            except ValueError:
                pass
    m = _NUM_DATE.search(text)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            pass
    return None


def canonical_url(base_url: str, href: str) -> str:
    parts = urlsplit(urljoin(base_url + "/", href.strip()))
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme, parts.netloc.lower(), path, parts.query, ""))


def url_key(url: str) -> str:
    """Birincil anahtar: yol kısmı, küçük harf, sondaki / atılmış."""
    return (urlsplit(url).path.rstrip("/") or "/").lower()


def parse_announcements(html: str, base_url: str, year: int) -> list[Announcement]:
    tree = HTMLParser(html)
    container = tree.css_first("#duyuru-kartlar") or tree.css_first(".duyuru-list")
    if container is None:
        raise ParseAnomaly("duyuru listesi (#duyuru-kartlar) sayfada bulunamadı")

    items: list[Announcement] = []
    seen_urls: set[str] = set()
    for a in container.css("a.duyuru-list-item"):
        href = a.attributes.get("href")
        if not href:
            continue
        url = canonical_url(base_url, href)
        if url in seen_urls:
            continue
        title_node = a.css_first(".duyuru-list-title")
        title = clean_ws(title_node.text() if title_node else (a.attributes.get("title") or ""))
        if not title:
            log.warning("başlıksız duyuru atlandı: %s", url)
            continue

        day = a.css_first(".duyuru-list-day")
        my = a.css_first(".duyuru-list-my")
        raw_date = clean_ws(f"{day.text() if day else ''} {my.text() if my else ''}")
        published = parse_tr_date(raw_date)
        if published is None:
            published = parse_tr_date(a.attributes.get("data-search-text") or "")
        if published is None:
            log.warning("tarih ayrıştırılamadı (%r): %s", raw_date, title)

        seen_urls.add(url)
        items.append(Announcement(url=url, title=title, published=published,
                                  raw_date_text=raw_date, year=year))
    return items


def check_counts(counts: dict[int, int], previous: dict[int, int] | dict[str, int]) -> None:
    """Sağlamlık kontrolü. counts: {yıl: bu çalıştırmadaki kayıt sayısı}.

    - Toplam 0 → anomali.
    - Bir yılın sayısı önceki çalıştırmadaki sayısının %50'sinden azsa → anomali.
      Önceki sayı MIN_PREVIOUS'tan azsa bakılmaz: Ocak başında 5 → 2 gibi oynamalar yapı değişikliği değildir.
      (Yeni yıl sayfasının ilk günlerde boş olması normaldir; önceki sayısı olmayan yıl kontrol edilmez.)
    """
    total = sum(counts.values())
    if total == 0:
        raise ParseAnomaly("0 duyuru ayrıştırıldı")
    prev = {int(k): int(v) for k, v in (previous or {}).items()}
    for y, n in counts.items():
        p = prev.get(y)
        if p and p >= MIN_PREVIOUS and n < p * 0.5:
            raise ParseAnomaly(f"{y} sayfasında {n} duyuru var, önceki çalıştırmada {p} vardı (%50 altı)")


def parse_detail_summary(html: str, title: str, limit: int = 300) -> str | None:
    """Detay sayfasının meta description'ından gövdenin başını çıkar (ENRICH için)."""
    tree = HTMLParser(html)
    meta = tree.css_first('meta[name="description"]')
    content = meta.attributes.get("content") if meta else None
    if not content:
        return None
    text = clean_ws(content)
    # Biçim: "DUYURU (19 Kasım 2026) <başlık> <gövde>"
    text = re.sub(r"^DUYURU\s*(\([^)]*\))?\s*", "", text)
    t = clean_ws(title)
    if text.startswith(t):
        text = text[len(t):].strip()
    if not text:
        return None
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
