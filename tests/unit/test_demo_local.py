import shutil
from pathlib import Path

import pytest

from scripts import demo_local


def test_missing_git_has_actionable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(SystemExit, match="Falta git.*Instale Git"):
        demo_local.prerequisites()


def test_missing_compose_has_actionable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(demo_local, "probe", lambda command: (False, ""))
    with pytest.raises(SystemExit, match="Compose v2.*up --wait"):
        demo_local.compose_command()


def test_existing_java_directory_is_preserved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(demo_local, "ROOT", tmp_path)
    (tmp_path / ".local" / "java").mkdir(parents=True)
    marker = tmp_path / ".local" / "java" / "keep"
    marker.write_text("owned elsewhere")
    with pytest.raises(SystemExit, match="sem ser clone Git"):
        demo_local.prepare_java()
    assert marker.read_text() == "owned elsewhere"
