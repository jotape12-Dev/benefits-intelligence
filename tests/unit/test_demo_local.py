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


@pytest.mark.parametrize(
    ("version", "help_ok", "help_text"),
    [("2.24.0", True, "up --build"), ("2.24.0", False, "up --wait"), ("1.29.0", True, "up --wait")],
)
def test_compose_requires_supported_version_and_wait(
    monkeypatch: pytest.MonkeyPatch, version: str, help_ok: bool, help_text: str
) -> None:
    def probe(command: list[str]) -> tuple[bool, str]:
        return (True, version) if command[-2:] == ["version", "--short"] else (help_ok, help_text)

    monkeypatch.setattr(demo_local, "probe", probe)
    with pytest.raises(SystemExit, match="Compose v2.*up --wait"):
        demo_local.compose_command()


def test_unexpected_remote_is_rejected_before_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from unittest.mock import Mock

    monkeypatch.setattr(demo_local, "ROOT", tmp_path)
    (tmp_path / ".local" / "java" / ".git").mkdir(parents=True)
    monkeypatch.setattr(
        "subprocess.check_output", Mock(return_value="https://example.invalid/other.git\n")
    )
    run = Mock()
    monkeypatch.setattr(demo_local, "run", run)
    with pytest.raises(SystemExit, match="origem diferente"):
        demo_local.prepare_java()
    run.assert_not_called()


@pytest.mark.parametrize(
    ("python", "java", "javac", "message"),
    [
        ("3.14", 'openjdk version "17.0.1"', "javac 17.0.1", "Falta Python 3.15"),
        ("3.15", 'openjdk version "21.0.1"', "javac 17.0.1", "Use JDK 17"),
        ("3.15", 'openjdk version "17.0.1"', "javac 21.0.1", "Use JDK 17"),
        ("3.15", 'openjdk version "17.0.1"', "javac 17.0.1", None),
    ],
)
def test_prerequisite_versions(
    monkeypatch: pytest.MonkeyPatch, python: str, java: str, javac: str, message: str | None
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: name)

    def probe(command: list[str]) -> tuple[bool, str]:
        if command[-1] == "import venv, ensurepip":
            return True, ""
        if "-c" in command:
            return True, python
        if command == ["java", "-version"]:
            return True, java
        if command == ["javac", "-version"]:
            return True, javac
        return True, ""

    monkeypatch.setattr(demo_local, "probe", probe)
    monkeypatch.setattr(demo_local, "compose_command", lambda: ["docker", "compose"])
    if message:
        with pytest.raises(SystemExit, match=message):
            demo_local.prerequisites()
    else:
        assert demo_local.prerequisites() == ("python3.15", ["docker", "compose"])


def test_down_only_invokes_stack_shutdown(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    monkeypatch.setattr(demo_local, "ROOT", tmp_path)
    monkeypatch.setattr("sys.argv", ["demo_local.py", "--down"])
    monkeypatch.chdir(tmp_path)
    compose = Mock(return_value=["docker", "compose"])
    run = Mock()
    prepare = Mock(side_effect=AssertionError("Não deve clonar Java ao desligar"))
    prerequisites = Mock(side_effect=AssertionError("Não deve exigir JDK ao desligar"))
    monkeypatch.setattr(demo_local, "compose_command", compose)
    monkeypatch.setattr(demo_local, "run", run)
    monkeypatch.setattr(demo_local, "prepare_java", prepare)
    monkeypatch.setattr(demo_local, "prerequisites", prerequisites)
    demo_local.main()
    compose.assert_called_once_with()
    run.assert_called_once()
    assert run.call_args.args[0] == ["make", "down"]
    assert run.call_args.args[1]["JAVA_API_REF"] == demo_local.JAVA_REF
    prepare.assert_not_called()
    prerequisites.assert_not_called()
