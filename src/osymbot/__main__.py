"""CLI: python -m osymbot run | get-chat-id | test-message | classify "<başlık>"."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .app import run
from .classify import Classifier
from .config import Settings
from .decide import decide
from .notifier import RedactingFormatter, Telegram, TelegramError, discover_chats
from .parser import Announcement


def setup_logging(settings: Settings) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s", settings.bot_token))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(getattr(logging, settings.log_level, logging.INFO))
    # httpx istek URL'lerini INFO'da loglar; Telegram URL'si token içerir → sustur.
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)


def cmd_run(settings: Settings, args) -> int:
    html = [Path(p) for p in args.html] if args.html else None
    return run(settings, dry_run=args.dry_run, html_files=html)


def cmd_get_chat_id(settings: Settings, args) -> int:
    if not settings.bot_token:
        print("Önce .env dosyasına TELEGRAM_BOT_TOKEN yaz.", file=sys.stderr)
        return 1
    tg = Telegram(settings.bot_token)
    try:
        me = tg.get_me()
        updates = tg.get_updates()
    except TelegramError as exc:
        print(f"Telegram hatası: {exc}", file=sys.stderr)
        return 1
    chats = discover_chats(updates)
    if not chats:
        print(f"Hiç mesaj bulunamadı. Telegram'da @{me.get('username', 'botun')} ile sohbeti aç, "
              "bir mesaj yaz (ör. /start) ve bu komutu tekrar çalıştır.")
        return 1
    print("Bulunan chat id'ler (TELEGRAM_CHAT_IDS'e yaz):")
    for cid, desc in chats.items():
        print(f"  {cid}    ({desc})")
    return 0


def cmd_test_message(settings: Settings, args) -> int:
    settings.require_telegram()
    tg = Telegram(settings.bot_token)
    rc = 0
    for chat in settings.chat_ids:
        try:
            tg.send(chat, "✅ Bot çalışıyor — ÖSYM duyuru bildirimleri bu sohbete gelecek.")
            print(f"gönderildi: {chat}")
        except TelegramError as exc:
            print(f"HATA ({chat}): {exc}", file=sys.stderr)
            rc = 1
    return rc


def cmd_classify(settings: Settings, args) -> int:
    clf = Classifier.from_dir(settings.config_dir).with_overrides(settings.exam_notify)
    title = " ".join(args.title)
    ann = Announcement(url="", title=title, published=None, raw_date_text="", year=0)
    d = decide(ann, clf, settings)
    print(f"başlık   : {title}")
    print(f"sınav    : {d.exam.id + ' — ' + d.exam.name + f' ({d.exam.audience}, notify={d.exam.notify})' if d.exam else 'BİLİNMİYOR (❓)'}")
    print(f"olay     : {d.event.id} — {d.event.emoji} {d.event.label}")
    print(f"öncelik  : {d.event.priority}")
    print(f"gönderilir mi: {'EVET' if d.send else 'HAYIR'} ({d.reason})")
    return 0


def cmd_serve(settings: Settings, args) -> int:
    from .web import serve
    return serve(lambda: Settings.load(args.env_file), args.host, args.port)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="osymbot", description="ÖSYM duyuru → Telegram bildirim botu")
    ap.add_argument("--env-file", type=Path, default=None, help=".env yolu (varsayılan: proje kökü)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="duyuruları kontrol et ve yenileri gönder")
    p.add_argument("--dry-run", action="store_true", help="Telegram'a gönderme, state'i yazma; ne gideceğini yazdır")
    p.add_argument("--html", action="append", metavar="DOSYA",
                   help="siteyi çekmek yerine kayıtlı HTML kullan (test için; birden fazla verilebilir)")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("get-chat-id", help="bota yazdıktan sonra chat id'ni göster")
    p.set_defaults(func=cmd_get_chat_id)

    p = sub.add_parser("test-message", help="'✅ Bot çalışıyor' mesajı gönder")
    p.set_defaults(func=cmd_test_message)

    p = sub.add_parser("classify", help="bir başlığın nasıl sınıflandırılacağını göster")
    p.add_argument("title", nargs="+")
    p.set_defaults(func=cmd_classify)

    p = sub.add_parser("serve", help="web paneli + günlük zamanlayıcı (Docker'da bu çalışır)")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=3201)
    p.set_defaults(func=cmd_serve)

    args = ap.parse_args(argv)
    try:
        settings = Settings.load(args.env_file)
    except ValueError as exc:
        print(f"Ayar hatası: {exc}", file=sys.stderr)
        return 1
    setup_logging(settings)
    return args.func(settings, args)


if __name__ == "__main__":
    sys.exit(main())
