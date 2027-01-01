"""Shared test fixtures."""

import json
import os
import stat
from collections.abc import Callable
from pathlib import Path

import pytest

from ripper.config.settings import Settings

FAKE_MAKEMKVCON = Path(__file__).parent / "fake_makemkvcon.py"

InsertDisc = Callable[..., None]


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch) -> None:
    """Keep tests away from the developer's real config and services."""
    monkeypatch.setattr(Settings, "CONFIG_PATH", tmp_path / "config.toml")
    for name in list(os.environ):
        if name.startswith("RIPPER_"):
            monkeypatch.delenv(name)


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings with temp directories and no network services."""
    return Settings(
        staging_dir=tmp_path / "staging",
        movies_dir=tmp_path / "movies",
        tv_dir=tmp_path / "tv",
        device="/dev/null",
        discdb_enabled=False,
        notify_terminal=False,
        auto_eject=False,
    )


@pytest.fixture
def insert_disc(tmp_path, monkeypatch) -> InsertDisc:
    """Put a fake makemkvcon on PATH; call the result to change the disc.

    Titles are (source file, seconds, size) tuples or full dicts.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    command = bin_dir / "makemkvcon"
    command.write_text(FAKE_MAKEMKVCON.read_text())
    command.chmod(command.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    disc_file = tmp_path / "disc.json"
    monkeypatch.setenv("FAKE_DISC", str(disc_file))

    def _insert(titles: list, name: str = "TEST_DISC", **options: object) -> None:
        rows = [
            t
            if isinstance(t, dict)
            else dict(zip(("source", "seconds", "size"), t, strict=True))
            for t in titles
        ]
        disc_file.write_text(json.dumps({"name": name, "titles": rows, **options}))

    return _insert


@pytest.fixture
def answers(monkeypatch) -> Callable[..., list[str]]:
    """Script replies to input(). Prompts shown are collected in the result."""

    def _script(*replies: str | type[BaseException]) -> list[str]:
        prompts: list[str] = []
        queue = list(replies)

        def _input(prompt: str = "") -> str:
            prompts.append(prompt)
            if not queue:
                raise EOFError
            reply = queue.pop(0)
            if isinstance(reply, str):
                return reply
            raise reply

        monkeypatch.setattr("builtins.input", _input)
        return prompts

    return _script
