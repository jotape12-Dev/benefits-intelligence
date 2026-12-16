import json
import signal
import subprocess
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import pytest

from evals import dev


def test_live_requires_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("EVAL_LIVE", raising=False)
    with pytest.raises(SystemExit, match="Live desativado"):
        dev.require_live()


@pytest.mark.parametrize("live", [False, True])
def test_dev_ignores_other_splits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, live: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    Path("evals").mkdir()
    Path("evals/cases.jsonl").write_text(
        '{"split":"test","caseId":"excluded"}\n{"split":"dev","caseId":"included"}\n'
    )
    monkeypatch.setattr(dev, "postgres", lambda: nullcontext("unused"))

    def check_runner(command: list[str], **kwargs: object) -> None:
        assert command[command.index("--split") + 1] == "dev"
        assert "--allow-frozen-test" not in command
        path = Path(command[command.index("--cases") + 1])
        assert json.loads(path.read_text()) == {"split": "dev", "caseId": "included"}
        assert command[command.index("--c-mode") + 1] == ("live" if live else "replay")
        (tmp_path / "dev_variants_ABC.jsonl").write_text("")

    monkeypatch.setattr(subprocess, "run", check_runner)
    with pytest.raises(SystemExit, match="Predições incompletas"):
        dev.evaluate(tmp_path, live=live)


@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
@pytest.mark.parametrize("stage", ["startup", "active", "cleanup"])
def test_postgres_signal_cleanup(sig: signal.Signals, stage: str) -> None:
    def start(command: list[str], **kwargs: object) -> str:
        if command[1] == "run":
            if stage == "startup":
                signal.raise_signal(sig)
            return "isolated-id"
        return "127.0.0.1:54321"

    def remove(command: list[str], **kwargs: object) -> None:
        assert command == ["docker", "rm", "-f", "isolated-id"]
        if stage == "cleanup":
            signal.raise_signal(sig)

    # Protege o processo pytest mesmo se o registro do tratador regredir.
    previous = signal.signal(sig, signal.SIG_IGN)
    try:
        with (
            patch("subprocess.check_output", side_effect=start),
            patch("subprocess.run", side_effect=remove) as cleanup,
            patch("psycopg.connect"),
            pytest.raises(SystemExit) as stopped,
            dev.postgres(),
        ):
            assert stage != "startup"
            if stage == "active":
                signal.raise_signal(sig)
                pytest.fail("A avaliação continuou após o sinal")
        assert stopped.value.code == 128 + sig
        cleanup.assert_called_once()
        assert signal.getsignal(sig) == signal.SIG_IGN
    finally:
        signal.signal(sig, previous)
