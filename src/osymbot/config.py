"""Ayarlar: ortam değişkenleri + .env (gerçek ortam değişkeni .env'i ezer)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .store import TIME_RE, SettingsStore, validate_preferences

def _find_root() -> Path:
    """Proje kökü (config/, .env, data/ burada): OSYMBOT_HOME > çalışma dizini > kaynak ağacı."""
    if os.environ.get("OSYMBOT_HOME"):
        return Path(os.environ["OSYMBOT_HOME"]).expanduser().resolve()
    cwd = Path.cwd()
    if (cwd / "config" / "exams.yaml").is_file():
        return cwd
    src_root = Path(__file__).resolve().parents[2]  # `pip install -e .` ile kurulduysa
    if (src_root / "config" / "exams.yaml").is_file():
        return src_root
    return cwd


PROJECT_ROOT = _find_root()

PRIORITY_RANK = {"low": 0, "medium": 1, "high": 2}

_TR_ASCII = str.maketrans("çğıöşüÇĞİÖŞÜâîûÂÎÛ", "cgiosuCGIOSUaiuAIU")


def parse_env_file(path: Path) -> dict[str, str]:
    """Basit .env ayrıştırıcı: KEY=value, '#' yorumları, tırnaklı değerler."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if value[:1] in ("'", '"') and value[-1:] == value[:1] and len(value) >= 2:
            value = value[1:-1]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
            if value.startswith("#"):
                value = ""
        values[key] = value
    return values


def _bool(v: str) -> bool:
    return v.strip().lower() in ("1", "true", "yes", "on", "evet")


def _choice(name: str, v: str, choices: tuple[str, ...]) -> str:
    v = v.strip().lower()
    if v not in choices:
        raise ValueError(f"{name}={v!r} geçersiz; seçenekler: {', '.join(choices)}")
    return v


@dataclass
class Settings:
    bot_token: str = ""
    chat_ids: list[str] = field(default_factory=list)
    base_url: str = "https://osym.gov.tr"
    tz: str = "Europe/Istanbul"
    log_level: str = "INFO"
    unknown_policy: str = "send"
    niche_policy: str = "skip"
    min_priority: str = "medium"
    bootstrap_digest_days: int = 0
    max_items_per_message: int = 8
    digest_threshold: int = 3
    enrich: bool = False
    reminders: bool = True
    run_time: str = "12:00"
    exam_notify: dict[str, str] = field(default_factory=dict)
    chat_names: dict[str, str] = field(default_factory=dict)
    user_agent: str = "osym-telegram-bot/1.0 (kisisel kullanim)"
    state_path: Path = PROJECT_ROOT / "data" / "state.json"
    config_dir: Path = PROJECT_ROOT / "config"

    @classmethod
    def load(cls, env_file: Path | None = None, environ: dict[str, str] | None = None) -> "Settings":
        env_file = env_file if env_file is not None else PROJECT_ROOT / ".env"
        merged = parse_env_file(env_file)
        # Boş ortam değişkeni (ör. tanımsız Actions secret'ı) .env değerini silmesin.
        merged.update({k: v for k, v in (os.environ if environ is None else environ).items() if v.strip()})

        def get(key: str, default: str) -> str:
            v = merged.get(key, "")
            return v if v.strip() != "" else default

        state_path = Path(get("STATE_PATH", "data/state.json"))
        if not state_path.is_absolute():
            state_path = PROJECT_ROOT / state_path
        config_dir = Path(get("CONFIG_DIR", "config"))
        if not config_dir.is_absolute():
            config_dir = PROJECT_ROOT / config_dir

        ua = get("HTTP_USER_AGENT", cls.user_agent).translate(_TR_ASCII)
        ua = ua.encode("ascii", "ignore").decode("ascii").strip() or cls.user_agent

        run_time = get("RUN_TIME", "12:00")
        if not TIME_RE.match(run_time):
            raise ValueError(f"RUN_TIME={run_time!r} geçersiz (SS:DD)")

        settings = cls(
            bot_token=get("TELEGRAM_BOT_TOKEN", "").strip(),
            chat_ids=[c.strip() for c in get("TELEGRAM_CHAT_IDS", "").split(",") if c.strip()],
            base_url=get("OSYM_BASE_URL", cls.base_url).rstrip("/"),
            tz=get("TZ", cls.tz),
            log_level=get("LOG_LEVEL", cls.log_level).upper(),
            unknown_policy=_choice("UNKNOWN_POLICY", get("UNKNOWN_POLICY", "send"), ("send", "skip")),
            niche_policy=_choice("NICHE_POLICY", get("NICHE_POLICY", "skip"), ("send", "skip")),
            min_priority=_choice("MIN_PRIORITY", get("MIN_PRIORITY", "medium"), tuple(PRIORITY_RANK)),
            bootstrap_digest_days=int(get("BOOTSTRAP_DIGEST_DAYS", "0")),
            max_items_per_message=max(1, int(get("MAX_ITEMS_PER_MESSAGE", "8"))),
            digest_threshold=max(1, int(get("DIGEST_THRESHOLD", "3"))),
            enrich=_bool(get("ENRICH", "false")),
            reminders=_bool(get("REMINDERS", "true")),
            run_time=run_time,
            user_agent=ua,
            state_path=state_path,
            config_dir=config_dir,
        )
        settings._apply_store()
        return settings

    @property
    def store(self) -> SettingsStore:
        return SettingsStore(self.state_path.with_name("settings.json"))

    @property
    def telegram_ready(self) -> bool:
        return bool(self.bot_token and self.chat_ids)

    def _apply_store(self) -> None:
        """Panelden kaydedilen ayarlar .env ve ortam değişkenlerini ezer."""
        saved = self.store.read()
        prefs = {k: v for k, v in (saved.get("preferences") or {}).items()}
        for key, value in validate_preferences(prefs).items():
            setattr(self, key, value)
        if saved.get("bot_token"):
            self.bot_token = saved["bot_token"]
            self.chat_ids = list(saved.get("chat_ids") or [])
        elif "chat_ids" in saved:
            self.chat_ids = list(saved["chat_ids"])
        self.chat_names = dict(saved.get("chat_names") or {})
        self.exam_notify = dict(saved.get("exam_notify") or {})

    def require_telegram(self) -> None:
        if not self.bot_token:
            raise SystemExit("TELEGRAM_BOT_TOKEN tanımlı değil (.env dosyasına ekle).")
        if not self.chat_ids:
            raise SystemExit("TELEGRAM_CHAT_IDS tanımlı değil (önce `python -m osymbot get-chat-id`).")
