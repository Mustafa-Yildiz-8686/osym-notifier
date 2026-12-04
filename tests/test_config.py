import pytest

from osymbot.config import PROJECT_ROOT, Settings, parse_env_file


def test_env_example_parses_with_inline_comments():
    env = parse_env_file(PROJECT_ROOT / ".env.example")
    assert env["TELEGRAM_BOT_TOKEN"] == ""
    assert env["UNKNOWN_POLICY"] == "send"
    assert env["MIN_PRIORITY"] == "medium"
    assert env["HTTP_USER_AGENT"] == "osym-telegram-bot/1.0 (kisisel kullanim)"


def test_environment_overrides_env_file(tmp_path):
    f = tmp_path / ".env"
    f.write_text('TELEGRAM_BOT_TOKEN="from-file"\nTELEGRAM_CHAT_IDS=1, 2 ,\nNICHE_POLICY=send # yorum\n'
                 'HTTP_USER_AGENT=bot (kişisel kullanım)\n', encoding="utf-8")
    # STATE_PATH tmp'de: gerçek data/settings.json (panel ayarları) teste karışmasın.
    s = Settings.load(f, environ={"TELEGRAM_BOT_TOKEN": "from-env", "STATE_PATH": str(tmp_path / "state.json")})
    assert s.bot_token == "from-env"
    assert s.chat_ids == ["1", "2"]
    assert s.niche_policy == "send"
    assert s.user_agent == "bot (kisisel kullanim)"  # HTTP başlığı ASCII olmalı


def test_invalid_policy_rejected(tmp_path):
    with pytest.raises(ValueError):
        Settings.load(tmp_path / "yok", environ={"MIN_PRIORITY": "urgent", "STATE_PATH": str(tmp_path / "s.json")})
