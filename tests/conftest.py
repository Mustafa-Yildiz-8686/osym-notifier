from __future__ import annotations

from pathlib import Path

import pytest

from osymbot.classify import Classifier
from osymbot.config import PROJECT_ROOT, Settings

FIXTURES = Path(__file__).parent / "fixtures"
LIVE_FIXTURE = FIXTURES / "duyurular_20261119.html"


@pytest.fixture(scope="session")
def classifier() -> Classifier:
    return Classifier.from_dir(PROJECT_ROOT / "config")


@pytest.fixture(scope="session")
def live_html() -> str:
    return LIVE_FIXTURE.read_text(encoding="utf-8")


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        bot_token="123456:SECRET-TOKEN-abc",
        chat_ids=["111"],
        state_path=tmp_path / "state.json",
        config_dir=PROJECT_ROOT / "config",
    )


def make_list_html(items: list[tuple[str, str, int, str]]) -> str:
    """items: (href, title, day, 'Kasım 2026') → ÖSYM liste yapısında minimal HTML."""
    rows = []
    for href, title, day, my in items:
        rows.append(
            f'<a class="duyuru-list-item" href="{href}" title="{title}" data-search-text="{title}">'
            f'<div class="duyuru-list-date"><span class="duyuru-list-day">{day}</span>'
            f'<span class="duyuru-list-my">{my}</span></div>'
            f'<div class="duyuru-list-body"><span class="duyuru-list-title">{title}</span></div></a>'
        )
    return f'<html><body><div class="duyuru-list" id="duyuru-kartlar">{"".join(rows)}</div></body></html>'
