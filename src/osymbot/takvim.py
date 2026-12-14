"""ÖSYM sınav takvimi: başvuru hatırlatmaları ve tarih değişikliği bildirimleri.

Kaynak: /Sayfa/SinavTakvimi (14.12.2026'da doğrulandı). Her sınav bir satır:

    <tr class="st-takvim-list-row">
      <div class="st-takvim-list-sinav-adi">2027-MSÜ</div>
      <td data-label="Başvuru Tarihi">13.01.2027<br>10.02.2027</td>
      <td data-label="Geç Başvuru Tarihi">16.02.2027 10:00<br>16.02.2027 23:59</td> ...

Tarihler state'te "2027-01-13" ya da "2027-01-13T10:30" olarak tutulur. Site okunamazsa hatırlatmalar
son okunan takvimle gönderilmeye devam eder.
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta

from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .classify import Classifier, normalize
from .config import Settings
from .decide import UNKNOWN_TAG, exam_enabled
from .fetcher import Disallowed, FetchError, Fetcher
from .notifier import MAX_LEN, TelegramError, esc
from .parser import MIN_PREVIOUS, ParseAnomaly, clean_ws
from .state import State, utc_now_iso

log = logging.getLogger(__name__)

PATH = "/Sayfa/SinavTakvimi"
COLUMNS = {
    "pre": "Ön Başvuru Tarihi",
    "apply": "Başvuru Tarihi",
    "late": "Geç Başvuru Tarihi",
    "exam": "Sınav Tarihi",
}
LABELS = {"pre": "Ön başvuru", "apply": "Başvuru", "late": "Geç başvuru", "exam": "Sınav"}
WINDOWS = ("pre", "apply")  # hatırlatılan dönemler; geç başvuru mesajın içinde bilgi olarak yazılır
FAILURE_ALERT = 3
KEEP_DAYS = 60

_DATE = re.compile(r"(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2}):(\d{2}))?")


# ---- ayrıştırma -------------------------------------------------------------

def parse_span(text: str) -> list[str]:
    """'13.01.2027 10:30 10.02.2027' → ['2027-01-13T10:30', '2027-02-10']; tarih yoksa []."""
    out = []
    for d, m, y, hh, mm in _DATE.findall(text):
        try:
            if hh:
                out.append(datetime(int(y), int(m), int(d), int(hh), int(mm)).strftime("%Y-%m-%dT%H:%M"))
            else:
                out.append(date(int(y), int(m), int(d)).isoformat())
        except ValueError:
            log.warning("takvimde geçersiz tarih: %r", text)
    if len(out) > 1 and out[-1][:10] < out[0][:10]:
        log.warning("takvimde bitiş başlangıçtan önce: %r", text)
        return out[:1]
    return [out[0], out[-1]] if len(out) > 1 else out


def parse_calendar(html: str) -> dict[str, dict]:
    body = HTMLParser(html).css_first("#stTakvimListBody")
    if body is None:
        raise ParseAnomaly("takvim tablosu (#stTakvimListBody) sayfada bulunamadı")
    rows: dict[str, dict] = {}
    for tr in body.css(".st-takvim-list-row"):
        node = tr.css_first(".st-takvim-list-sinav-adi")
        name = clean_ws(node.text()) if node else ""
        if not name:
            continue
        cells = {td.attributes.get("data-label"): clean_ws(td.text(separator=" ")) for td in tr.css("td")}
        rows[normalize(name)] = {"name": name, **{k: parse_span(cells.get(label, "")) for k, label in COLUMNS.items()}}
    if not any(r["apply"] for r in rows.values()):
        raise ParseAnomaly("takvimde başvuru tarihi bulunamadı")
    return rows


def _day(s: str) -> date:
    return date.fromisoformat(s[:10])


def _upcoming(row: dict, today: date) -> bool:
    """Başvurusu ya da sınavı henüz geçmemiş mi?"""
    return any(row[k] and _day(row[k][-1]) >= today for k in COLUMNS)


def check_calendar(new: dict, old: dict, today: date) -> None:
    """Gelecekteki başvuruların yarısı birden kaybolduysa sayfa eksik gelmiştir; eski takvim korunur."""
    def count(rows):
        return sum(1 for r in rows.values() if r["apply"] and _day(r["apply"][-1]) >= today)
    n, p = count(new), count(old)
    if p >= MIN_PREVIOUS and n < p * 0.5:
        raise ParseAnomaly(f"takvimde {n} başvuru var, önceki okumada {p} vardı (%50 altı)")


# ---- metinler ---------------------------------------------------------------

def _fmt(s: str) -> str:
    text = f"{_day(s):%d.%m.%Y}"
    return f"{text} {s[11:]}" if len(s) > 10 else text


def fmt_span(span: list[str]) -> str:
    if not span:
        return "belirtilmemiş"
    if len(span) == 1 or span[0] == span[1]:
        return _fmt(span[0])
    if span[0][:10] == span[1][:10]:
        return f"{_fmt(span[0])}–{span[1][11:]}" if len(span[0]) > 10 and len(span[1]) > 10 else _fmt(span[1])
    return f"{_fmt(span[0])} – {_fmt(span[1])}"


def _tag(row: dict, classifier: Classifier) -> str:
    exam = classifier.classify_exam(row["name"])
    return exam.name if exam else UNKNOWN_TAG


def enabled(row: dict, classifier: Classifier, settings: Settings) -> bool:
    return exam_enabled(classifier.classify_exam(row["name"]), settings)[0]


# ---- değişiklikler ----------------------------------------------------------

def find_changes(old: dict, new: dict, today: date, classifier: Classifier, settings: Settings) -> list[str]:
    """Açık sınavların tarih değişiklikleri; aynı değişikliği yaşayan oturumlar tek metinde."""
    groups: dict[tuple[str, str], list[str]] = {}
    # Adı değişen satır "çıkarıldı" sayılmasın: yeni gelen satırlarda aynı sınav ve başvuru başlangıcı var mı?
    added = {(_tag(r, classifier), r["apply"][0][:10]) for k, r in new.items() if k not in old and r["apply"]}
    for key, before in old.items():
        if not _upcoming(before, today) and not (key in new and _upcoming(new[key], today)):
            continue
        if not enabled(before, classifier, settings):
            continue
        tag, after = _tag(before, classifier), new.get(key)
        if after is None:
            if not before["apply"] or _day(before["apply"][-1]) < today or (tag, before["apply"][0][:10]) in added:
                continue
            diff = f"❌ ÖSYM takviminden çıkarıldı (başvuru: {fmt_span(before['apply'])})"
        else:
            # Yalnızca gün değişiklikleri; sonradan saat eklenmesi bildirim gerektirmez.
            diff = "\n".join(
                f"{LABELS[k]}: <s>{fmt_span(before[k])}</s> → <b>{fmt_span(after[k])}</b>"
                for k in COLUMNS if [s[:10] for s in before[k]] != [s[:10] for s in after[k]])
        if diff:
            groups.setdefault((tag, diff), []).append((after or before)["name"])
    return [f"🔄 <b>{esc(tag)}</b> — takvim değişti\n" + "\n".join(f"• {esc(n)}" for n in names) + f"\n{diff}"
            for (tag, diff), names in groups.items()]


# ---- hatırlatmalar ----------------------------------------------------------

def phase(span: list[str], now: datetime) -> str | None:
    """Bugün bu dönem için hangi hatırlatma geçerli: "open" | "last" | None.  now: yerel saat.

    Bilgisayar tam gününde kapalıysa hatırlatma, dönem sürdükçe sonraki kontrolde yine gider.
    """
    if not span:
        return None
    today, start = now.date(), _day(span[0])
    if today < start - timedelta(days=1):
        return None
    if len(span) == 1:  # bitiş günü yazılmamış
        return "open" if today <= start else None
    end = _day(span[1])
    if today > end or (today == end and len(span[1]) > 10 and now.strftime("%H:%M") > span[1][11:]):
        return None
    return "last" if today >= start and today >= end - timedelta(days=1) else "open"


def _headline(kind: str, ph: str, span: list[str], today: date) -> str:
    what = "ön başvurular" if kind == "pre" else "başvurular"
    if ph == "last":
        which = "ön başvuru" if kind == "pre" else "başvuru"
        return f"⚠️ {{}} — {which} için {'bugün' if _day(span[1]) == today else 'yarın'} son gün"
    start = _day(span[0])
    if start > today:
        return f"⏰ {{}} — {what} yarın başlıyor"
    return f"⏰ {{}} — {what} {'bugün başlıyor' if start == today else 'sürüyor'}"


def due_reminders(rows: dict, now: datetime, classifier: Classifier, settings: Settings) -> list[tuple[list[str], str]]:
    """[(hatırlatma anahtarları, metin), …]; aynı sınavın aynı tarihli oturumları tek metinde."""
    groups: dict[tuple[str, str], dict[tuple[str, str], list[tuple[str, dict]]]] = {}
    for key, row in rows.items():
        for kind in WINDOWS:
            ph = phase(row[kind], now)
            if ph is None or not enabled(row, classifier, settings):
                continue
            rid = f"{key}|{kind}|{ph}|{row[kind][0 if ph == 'open' else 1][:10]}"
            head = _headline(kind, ph, row[kind], now.date()).format(f"<b>{esc(_tag(row, classifier))}</b>")
            details = [f"📝 {LABELS[kind]}: {fmt_span(row[kind])}"]
            if row["late"] and kind == "apply":
                details.append(f"🕓 Geç başvuru: {fmt_span(row['late'])}")
            groups.setdefault((row[kind][0][:10], head), {}).setdefault((kind, "\n".join(details)), []).append((rid, row))
    out = []
    for (_, head), parts in sorted(groups.items(), key=lambda g: g[0]):
        lines, ids = [head], []
        for (_, details), members in parts.items():
            for rid, row in members:
                ids.append(rid)
                lines.append(f"• {esc(row['name'])}" + (f" (sınav: {fmt_span(row['exam'])})" if row["exam"] else ""))
            lines.append(details)
        out.append((ids, "\n".join(lines)))
    return out


# ---- çalıştırma -------------------------------------------------------------

def _refresh(state: State, cal: dict, fetcher: Fetcher, settings: Settings, classifier: Classifier,
             now: datetime) -> str | None:
    """Takvimi siteden oku, değişiklikleri kuyruğa ekle. Gerekirse uyarı metni döndürür."""
    try:
        rows = parse_calendar(fetcher.fetch(settings.base_url + PATH).text)
        check_calendar(rows, cal.get("rows") or {}, now.date())
    except (FetchError, Disallowed, ParseAnomaly) as exc:
        log.warning("sınav takvimi okunamadı, son okunan kullanılıyor: %s", exc)
        today = now.date().isoformat()
        if cal.get("failed_on") != today:  # aynı günün tekrarları ve elle kontroller bir kez sayılır
            cal.update(failures=int(cal.get("failures") or 0) + 1, failed_on=today)
        if cal.get("failures", 0) >= FAILURE_ALERT and not cal.get("alerted"):
            return (f"⚠️ ÖSYM botu: sınav takvimi {cal['failures']} gündür okunamıyor ({esc(str(exc))}). "
                    "Başvuru hatırlatmaları son okunan takvime göre gönderiliyor.")
        return None
    for text in find_changes(cal.get("rows") or {}, rows, now.date(), classifier, settings):
        cal.setdefault("changes", []).append({"utc": utc_now_iso(now), "text": text, "sent_to": []})
    cal.update(rows=rows, fetched_utc=utc_now_iso(now), failures=0, failed_on=None, alerted=False)
    log.info("sınav takvimi okundu: %d satır", len(rows))
    return None


def _pack(blocks: list[tuple[list[dict], str]], limit: int) -> list[tuple[list[dict], str]]:
    """Metinleri Telegram sınırını aşmayan mümkün olduğunca az mesajda birleştir."""
    out: list[tuple[list[dict], str]] = []
    for entries, text in blocks:
        if out and len(out[-1][1]) + len(text) + 2 <= limit:
            out[-1] = (out[-1][0] + entries, out[-1][1] + "\n\n" + text)
        else:
            out.append((entries, text))
    return out


def run_calendar(state: State, settings: Settings, classifier: Classifier, sink, chat_ids: list[str],
                 fetcher: Fetcher | None, now: datetime, *, silent: bool = False,
                 save=lambda: None) -> tuple[int, bool]:
    """Takvimi güncelle, vakti gelen hatırlatmaları ve değişiklikleri gönder.

    now: yerel saat. fetcher=None: siteye gitme, son okunan takvimi kullan.
    Döner: (gönderilen hatırlatma/değişiklik sayısı, Telegram hatası oldu mu)
    """
    cal = state.data.setdefault("calendar", {})
    alert = _refresh(state, cal, fetcher, settings, classifier, now) if fetcher else None
    if silent:
        return 0, False
    failed = False
    if alert:
        for chat in chat_ids:
            try:
                sink.send(chat, alert)
                cal["alerted"] = True
            except TelegramError as exc:
                log.error("uyarı mesajı gönderilemedi (%s): %s", chat, exc)

    reminders = state.data.setdefault("reminders", {})
    cutoff = utc_now_iso(now - timedelta(days=KEEP_DAYS))
    for rid in [r for r, e in reminders.items() if e["utc"] < cutoff and r.rsplit("|", 1)[-1] < cutoff[:10]]:
        del reminders[rid]

    link = f"🔗 {esc(settings.base_url + PATH)}"
    due = [([reminders.get(i) or {"id": i, "utc": utc_now_iso(now), "sent_to": []} for i in ids], text)
           for ids, text in due_reminders(cal.get("rows") or {}, now, classifier, settings)]
    blocks = due + [([c], c["text"]) for c in cal.get("changes") or []]
    touched: set[int] = set()
    for chat in chat_ids:
        todo = [b for b in blocks if any(chat not in e["sent_to"] for e in b[0])]
        for entries, text in _pack(todo, MAX_LEN - len(link) - 1):
            try:
                sink.send(chat, f"{text}\n{link}")
            except TelegramError as exc:
                failed = True
                log.error("hatırlatma gönderilemedi (chat %s): %s", chat, exc)
                break
            for e in entries:
                if chat not in e["sent_to"]:
                    e["sent_to"].append(chat)
                touched.add(id(e))
                if "id" in e:
                    reminders[e["id"]] = e
            save()  # gönderim ortasında kapanırsa aynı mesaj tekrar gitmesin
    cal["changes"] = [c for c in cal.get("changes") or [] if not set(chat_ids) <= set(c["sent_to"])]
    return sum(1 for entries, _ in blocks if any(id(e) in touched for e in entries)), failed


def upcoming(state: State, classifier: Classifier, settings: Settings, today: date) -> list[dict]:
    """Panel için: başvurusu (geç başvuru dahil) bitmemiş sınavlar, başlangıç sırasıyla."""
    out = []
    for row in (state.data.get("calendar", {}).get("rows") or {}).values():
        ends = [row[k][-1] for k in ("pre", "apply", "late") if row[k]]
        if not row["apply"] or _day(max(ends)) < today:
            continue
        text = {k: fmt_span(row[k]) if row[k] else "" for k in COLUMNS}
        out.append({"name": row["name"], "on": enabled(row, classifier, settings),
                    "start": (row["pre"] or row["apply"])[0], "pre": text["pre"], "apply": text["apply"],
                    "late": text["late"], "exam_date": text["exam"]})
    return sorted(out, key=lambda r: (r["start"], r["name"]))
