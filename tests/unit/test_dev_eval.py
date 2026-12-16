import json
import subprocess
from contextlib import nullcontext
from pathlib import Path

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
