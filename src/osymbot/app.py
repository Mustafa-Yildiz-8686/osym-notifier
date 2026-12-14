"""Bir çalıştırmanın tamamı: çek → ayrıştır → karar ver → gönder → state."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import health
from .classify import Classifier
from .config import Settings
from .decide import Decision, decide
from .fetcher import Blocked, Disallowed, FetchError, Fetcher, Page
from .notifier import Telegram, TelegramError, digest_chunks, format_digest, format_single
from .parser import Announcement, ParseAnomaly, check_counts, parse_announcements, parse_detail_summary, url_key
from .state import State, secondary_key, utc_now_iso
from .store import Busy, run_lock
from .takvim import run_calendar

log = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_PARSE_ANOMALY = 2
EXIT_TELEGRAM = 3
EXIT_BUSY = 4
HISTORY_LIMIT = 60


class Sink:
    """Mesaj hedefi: gerçek Telegram ya da --dry-run için ekrana yazdırma."""

    def __init__(self, telegram: Telegram | None = None, out=print):
        self.telegram = telegram
        self.out = out
        self.sent: list[tuple[str, str]] = []

    def send(self, chat_id: str, text: str) -> None:
        if self.telegram is None:
            self.out(f"----- [dry-run] → {chat_id} -----\n{text}\n")
        else:
            self.telegram.send(chat_id, text)
        self.sent.append((chat_id, text))


@dataclass
class Stats:
    fetched: int = 0
    new: int = 0
    to_send: int = 0
    sent: int = 0
    skipped: dict[str, int] = field(default_factory=dict)
    pending: int = 0
    reminders: int = 0

    def skip(self, reason: str) -> None:
        self.skipped[reason] = self.skipped.get(reason, 0) + 1


def years_to_fetch(today) -> list[int]:
    # Ocak'ta önceki yılın sayfası da çekilir (yılbaşı öncesi duyurular kaçmasın).
    return [today.year - 1, today.year] if today.month == 1 else [today.year]


def early_year(today) -> int | None:
    """Yıl sonuna doğru ÖSYM bazı duyuruları yalnızca GELECEK yılın sayfasına koyuyor
    (ör. 19.11.2026 tarihli KPSS sonuçları yalnızca /Index/2027'deydi)."""
    return today.year + 1 if today.month >= 10 else None


def _alert(sink: Sink, chat_ids: list[str], text: str) -> bool:
    ok = False
    for chat in chat_ids:
        try:
            sink.send(chat, text)
            ok = True
        except TelegramError as exc:
            log.error("uyarı mesajı gönderilemedi (%s): %s", chat, exc)
    return ok


def run(settings: Settings, *, dry_run: bool = False, **kw) -> int:
    """Tek kontrol. Gerçek çalıştırmalar kilitlidir; kilit doluysa EXIT_BUSY döner."""
    if dry_run:
        return _run(settings, dry_run=True, **kw)
    settings.require_telegram()
    try:
        with run_lock(settings.state_path.with_name(".run.lock")):
            return _run(settings, **kw)
    except Busy:
        log.warning("başka bir kontrol zaten çalışıyor")
        return EXIT_BUSY


def _run(settings: Settings, *, dry_run: bool = False, classifier: Classifier | None = None,
         fetcher: Fetcher | None = None, telegram: Telegram | None = None,
         html_files: list[Path] | None = None, now: datetime | None = None, out=print,
         trigger: str = "cli", count_failure: bool = True) -> int:
    started = time.monotonic()
    tz = ZoneInfo(settings.tz)
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(tz).date()
    classifier = (classifier or Classifier.from_dir(settings.config_dir)).with_overrides(settings.exam_notify)
    state = State.load(settings.state_path)

    if dry_run:
        sink = Sink(None, out)
        chat_ids = settings.chat_ids or ["<chat>"]
    else:
        sink = Sink(telegram or Telegram(settings.bot_token))
        chat_ids = settings.chat_ids

    own_fetcher = fetcher is None and not html_files
    if own_fetcher:
        fetcher = Fetcher(settings.base_url, settings.user_agent)

    stats = Stats()

    def calendar(outcome: str) -> bool:
        """Takvim adımı her kontrolün sonunda çalışır; hatası duyuru kontrolünü etkilemez. False: Telegram hatası."""
        if html_files or not settings.reminders:
            return True
        site_ok = outcome not in ("network", "blocked")  # siteye ulaşılamadıysa son okunan takvim kullanılır
        try:
            stats.reminders, failed = run_calendar(
                state, settings, classifier, sink, chat_ids, fetcher if site_ok else None, now.astimezone(tz),
                silent=not state.bootstrapped or outcome == "bootstrap",
                save=(lambda: None) if dry_run else state.save)
            return not failed
        except Exception:
            log.exception("takvim adımı başarısız")
            return True

    def finish(code: int, outcome: str, detail: str = "") -> int:
        if not dry_run:
            state.save()
        if not calendar(outcome) and code == EXIT_OK and outcome != "network":
            code, outcome = EXIT_TELEGRAM, "telegram"
        if not dry_run:
            state.data["history"] = (state.data.get("history") or [])[-(HISTORY_LIMIT - 1):] + [{
                "utc": utc_now_iso(now), "trigger": trigger, "outcome": outcome, "detail": detail,
                "fetched": stats.fetched, "new": stats.new, "sent": stats.sent,
                "skipped": sum(stats.skipped.values()), "pending": stats.pending,
                "reminders": stats.reminders,
            }]
            state.save()
        if own_fetcher and fetcher is not None:
            fetcher.close()
        return code

    # ---- 1) çek ----------------------------------------------------------
    pages: list[tuple[int, Page]] = []
    early: list[Announcement] = []  # gelecek yılın sayfası; sayı kontrolüne girmez
    try:
        if html_files:
            for p in html_files:
                pages.append((today.year, Page(str(p), 200, Path(p).read_text(encoding="utf-8"))))
        else:
            state.data["robots"] = fetcher.load_robots(state.data.get("robots"))
            for year in years_to_fetch(today):
                cache = state.data["http"].get(str(year)) or {}
                url = f"{settings.base_url}/Duyurular/Index/{year}"
                page = fetcher.fetch(url, cache.get("etag"), cache.get("last_modified"))
                pages.append((year, page))
            extra = early_year(today)
            if extra:
                # Ek sayfa: alınamazsa ya da boşsa asıl kontrolü bozmaz, yarın yine denenir.
                try:
                    page = fetcher.fetch(f"{settings.base_url}/Duyurular/Index/{extra}")
                    early = parse_announcements(page.text, settings.base_url, extra)
                except (FetchError, Disallowed, ParseAnomaly) as exc:
                    log.warning("%d sayfası okunamadı, atlanıyor: %s", extra, exc)
    except (FetchError, Disallowed) as exc:
        blocked = isinstance(exc, (Blocked, Disallowed))
        log.error("ÖSYM sayfası alınamadı: %s", exc)
        text = None
        if count_failure:  # aynı günün yeniden denemeleri ayrı başarısızlık sayılmaz
            text = health.record_failure(state, f"ÖSYM duyuru sayfası alınamadı ({exc})", now, tz, immediate=False)
        if text and _alert(sink, chat_ids, text):
            health.alert_sent(state, now)
        return finish(EXIT_BLOCKED if blocked else EXIT_OK, "blocked" if blocked else "network", str(exc))

    # ---- 2) ayrıştır ------------------------------------------------------
    announcements: list[Announcement] = []
    counts: dict[int, int] = {}
    try:
        for year, page in pages:
            if page.not_modified:
                log.info("%d sayfası değişmemiş (304)", year)
                continue
            items = parse_announcements(page.text, settings.base_url, year)
            counts[year] = counts.get(year, 0) + len(items)
            announcements.extend(items)
        if counts or not pages:
            check_counts(counts, state.data.get("last_counts") or {})
    except ParseAnomaly as exc:
        log.error("ayrıştırma anomalisi: %s", exc)
        text = health.record_failure(state, f"sayfa yapısı değişmiş olabilir — {exc}", now, tz, immediate=True)
        if text and _alert(sink, chat_ids, text):
            health.alert_sent(state, now)
        # Duyuru verisine dokunma; yalnızca sağlık alanları kaydedilir.
        return finish(EXIT_PARSE_ANOMALY, "anomaly", str(exc))

    announcements.extend(early)
    stats.fetched = len(announcements)
    recovery = health.record_success(state, now)
    if recovery and not _alert(sink, chat_ids, recovery):
        state.data["alert_active"] = True  # ulaşmadı; sonraki çalıştırmada tekrar denensin
    for year, page in pages:
        if not page.not_modified and not html_files:
            state.data["http"][str(year)] = {"etag": page.etag, "last_modified": page.last_modified}
    if counts:
        state.data["last_counts"] = {str(y): n for y, n in counts.items()}
        state.data["last_item_count"] = sum(counts.values())

    # ---- 3) yeni olanları bul (sayfa içi çiftler dahil) -------------------
    new: list[Announcement] = []
    run_keys: set[str] = set()
    for ann in announcements:
        k1, k2 = url_key(ann.url), secondary_key(ann.title, ann.published)
        if k1 in run_keys or k2 in run_keys or not state.is_new(ann):
            continue
        run_keys.update((k1, k2))
        new.append(ann)
    stats.new = len(new)

    # ---- 4) ilk çalıştırma: sessiz bootstrap ------------------------------
    if not state.bootstrapped:
        digest: list[Decision] = []
        cutoff = today - timedelta(days=settings.bootstrap_digest_days)
        for ann in new:
            state.mark(ann, sent=False, reason="bootstrap", now=now)
            if settings.bootstrap_digest_days > 0 and ann.published and ann.published > cutoff:
                d = decide(ann, classifier, settings)
                if d.send:
                    digest.append(d)
        state.data["bootstrapped"] = True
        log.info("ilk çalıştırma: %d duyuru 'görüldü' işaretlendi, mesaj gönderilmedi", len(new))
        if digest:
            digest.sort(key=lambda d: (d.ann.published, d.ann.title))
            digest_chats: dict[str, set[str]] = {}
            title = f"duyuru (son {settings.bootstrap_digest_days} gün, ilk kurulum özeti)"
            for chat in chat_ids:
                for text in format_digest(digest, max(settings.max_items_per_message, len(digest)), title):
                    try:
                        sink.send(chat, text)
                        for d in digest:
                            digest_chats.setdefault(d.ann.url, set()).add(chat)
                    except TelegramError as exc:
                        log.error("bootstrap özeti gönderilemedi (%s): %s", chat, exc)
            for d in digest:
                got = digest_chats.get(d.ann.url, set())
                if got:
                    stats.sent += 1
                    state.mark(d.ann, sent=True, sent_to=sorted(got), now=now)
        _log_summary(stats, started, bootstrap=True)
        state.prune(now)
        return finish(EXIT_OK, "bootstrap")

    # ---- 5) karar ----------------------------------------------------------
    queue: list[tuple[Decision, set[str]]] = []
    for ann, entry in state.pending():
        queue.append((decide(ann, classifier, settings), set(entry.get("sent_to") or [])))
    for ann in new:
        d = decide(ann, classifier, settings)
        if d.send:
            queue.append((d, set()))
        else:
            stats.skip(d.reason)
            if not dry_run:
                state.mark(ann, sent=False, reason=d.reason, now=now)
            log.info("atlandı (%s): %s", d.reason, ann.title)
    queue.sort(key=lambda q: (q[0].ann.published or today, q[0].ann.title))
    stats.to_send = len(queue)

    # ---- 6) gönder (chat bazında) -----------------------------------------
    telegram_failed = False
    summaries: dict[str, str | None] = {}
    for chat in chat_ids:
        items = [q for q in queue if chat not in q[1]]
        if not items:
            continue
        if len(items) <= settings.digest_threshold:
            batches = []
            for q in items:
                d = q[0]
                summary = None
                if settings.enrich and d.event.priority == "high" and fetcher is not None and not html_files:
                    if d.ann.url not in summaries:
                        summaries[d.ann.url] = _fetch_summary(fetcher, d.ann)
                    summary = summaries[d.ann.url]
                batches.append(([q], format_single(d, summary)))
        else:
            batches = [([items[i] for i in idxs], text)
                       for idxs, text in digest_chunks([d for d, _ in items], settings.max_items_per_message)]
        for group, text in batches:
            try:
                sink.send(chat, text)
            except TelegramError as exc:
                telegram_failed = True
                log.error("Telegram gönderimi başarısız (chat %s): %s", chat, exc)
                break  # bu chat'e kalanları bir sonraki çalıştırmada dene
            for d, sent_to in group:
                sent_to.add(chat)
                if not dry_run:
                    done = set(chat_ids) <= sent_to
                    state.mark(d.ann, sent=done, sent_to=sorted(sent_to), pending=not done,
                               reason="" if done else "gönderim bekliyor", now=now)
            if not dry_run:
                state.save()  # gönderim ortasında kapanırsa aynı mesaj tekrar gitmesin

    # ---- 7) state ----------------------------------------------------------
    for d, sent_to in queue:
        done = set(chat_ids) <= sent_to
        if done:
            stats.sent += 1
        else:
            stats.pending += 1
        if not dry_run:
            state.mark(d.ann, sent=done, sent_to=sorted(sent_to), pending=not done,
                       reason="" if done else "gönderim bekliyor", now=now)
    state.prune(now)
    _log_summary(stats, started)
    return finish(EXIT_TELEGRAM if telegram_failed else EXIT_OK, "telegram" if telegram_failed else "ok")


def _fetch_summary(fetcher: Fetcher, ann: Announcement) -> str | None:
    try:
        page = fetcher.fetch(ann.url)
        return parse_detail_summary(page.text, ann.title)
    except Exception as exc:  # zenginleştirme opsiyonel; hata mesajı engellemesin
        log.warning("detay sayfası alınamadı (%s): %s", ann.url, exc)
        return None


def _log_summary(stats: Stats, started: float, bootstrap: bool = False) -> None:
    log.info(
        "özet: çekilen=%d yeni=%d gönderilecek=%d gönderildi=%d bekleyen=%d atlanan=%s süre=%.1fs%s",
        stats.fetched, stats.new, stats.to_send, stats.sent, stats.pending,
        sum(stats.skipped.values()), time.monotonic() - started, " (bootstrap)" if bootstrap else "",
    )
    for reason, n in sorted(stats.skipped.items(), key=lambda kv: -kv[1]):
        log.info("  atlandı: %d × %s", n, reason)
