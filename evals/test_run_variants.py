"""Regressão do carregamento declarativo com entradas sintéticas próprias."""

import json
import sys
from pathlib import Path

import pytest

from evals.run_variants import main


def test_unknown_scenario_aborts_before_creating_predictions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    cases = tmp_path / "cases.jsonl"
    scenarios = tmp_path / "scenarios.json"
    output = tmp_path / "predictions"
    known = {
        "split": "dev",
        "caseId": "known",
        "seedScenario": "known",
        "timestampUtc": "2026-12-15T12:00:00Z",
        "persona": {"alias": "demo"},
        "input": {"question": "Qual foi minha última compra?"},
    }
    unknown = {**known, "caseId": "missing", "seedScenario": "other"}
    cases.write_text("\n".join(map(json.dumps, (known, unknown))), encoding="utf-8")
    scenarios.write_text('{"known":{"java":"ok","attempts":[]}}', encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "run_variants.py",
            "--cases",
            str(cases),
            "--scenarios",
            str(scenarios),
            "--out-dir",
            str(output),
            "--variants",
            "C",
        ],
    )

    with pytest.raises(SystemExit) as exc:
        main()

    assert exc.value.code == 2
    assert "caso 'missing': seedScenario sem definição ('other')" in capsys.readouterr().err
    assert not output.exists()
