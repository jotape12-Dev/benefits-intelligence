"""Avaliação de desenvolvimento isolada. Não encaminha argumentos ao executor."""

import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import FrameType
from typing import Any

import httpx
import psycopg
import yaml

from evals.run_eval import load_jsonl, render_markdown, run_evaluation

MODEL = "qwen2.5:7b-instruct"
OLLAMA = "http://127.0.0.1:11434"
# Omitir valor ou saldo reprova. Os textos sintéticos de fixtures/replay/explanations.json omitem
# nestes casos, e C em replay não avalia modelo nenhum. A lista é exata: mudou, o alvo falha.
REPLAY_OMISSIONS = {
    ("BI-EVAL-003", "availableCentsAtDecision"),
    ("BI-EVAL-004", "availableCentsAtDecision"),
    ("BI-EVAL-008", "availableCentsAtDecision"),
    ("BI-EVAL-010", "amountCents"),
    ("BI-EVAL-030", "amountCents"),
}


def require_live() -> None:
    if os.getenv("EVAL_LIVE") != "1":
        raise SystemExit(
            "Live desativado. Para autorizar Ollama local, use EVAL_LIVE=1 make eval-live."
        )
    try:
        with httpx.Client(trust_env=False, timeout=3) as client:
            models = client.get(f"{OLLAMA}/api/tags").raise_for_status().json()["models"]
            if any(item["name"] == MODEL for item in models):
                return
    except httpx.HTTPError, KeyError, TypeError, ValueError:
        pass
    raise SystemExit(f"Ollama local indisponível ou sem {MODEL} em {OLLAMA}.")


@contextmanager
def _container(image: str, password: str) -> Iterator[str]:
    pending: int | None = None
    active = False

    def terminate(signum: int, frame: FrameType | None) -> None:
        nonlocal pending
        if active:
            raise SystemExit(128 + signum)
        # Aguarde o ID do docker run ou o fim da remoção antes de sair.
        pending = signum

    with ExitStack() as handlers:
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            previous = signal.signal(sig, terminate)
            handlers.callback(signal.signal, sig, previous)

        container = subprocess.check_output(
            [
                "docker",
                "run",
                "--rm",
                "-d",
                "--tmpfs",
                "/var/lib/postgresql/data",
                "-p",
                "127.0.0.1::5432",
                "-e",
                "POSTGRES_PASSWORD",
                image,
            ],
            env={**os.environ, "POSTGRES_PASSWORD": password},
            text=True,
            start_new_session=True,
        ).strip()
        try:
            active = True
            if pending is not None:
                raise SystemExit(128 + pending)
            yield container
        finally:
            active = False
            subprocess.run(
                ["docker", "rm", "-f", container],
                check=True,
                stdout=subprocess.DEVNULL,
                start_new_session=True,
            )
        if pending is not None:
            raise SystemExit(128 + pending)


@contextmanager
def postgres() -> Iterator[str]:
    image = yaml.safe_load(Path("compose.yaml").read_text())["services"]["db"]["image"]
    password = secrets.token_hex(24)
    with _container(image, password) as container:
        binding = subprocess.check_output(
            ["docker", "port", container, "5432/tcp"], text=True
        ).strip()
        host, port = binding.split(":")
        if host != "127.0.0.1" or not port.isdecimal():
            raise SystemExit("Porta local do PostgreSQL inválida.")
        url = f"postgresql://postgres:{password}@127.0.0.1:{port}/postgres"
        deadline = time.monotonic() + 60
        while True:
            try:
                with psycopg.connect(url, connect_timeout=2):
                    break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise SystemExit("PostgreSQL temporário não ficou pronto.") from None
                time.sleep(0.4)
        yield url


def evaluate(work: Path, live: bool) -> int:
    mode = "live" if live else "offline"
    cases = work / "dev.jsonl"
    dev = [row for row in load_jsonl(Path("evals/cases.jsonl")) if row["split"] == "dev"]
    if not dev:
        raise SystemExit("Conjunto dev vazio.")
    cases.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in dev))
    with postgres() as url:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "evals.run_variants",
                "--cases",
                str(cases),
                "--split",
                "dev",
                "--variants",
                "A",
                "B",
                "C",
                "--out-dir",
                str(work),
                "--c-mode",
                "live" if live else "replay",
                "--ollama-url",
                OLLAMA,
                "--ollama-model",
                MODEL,
            ],
            env={**os.environ, "DATABASE_URL": url},
            check=True,
        )

    predictions = work / "dev_variants_ABC.jsonl"
    rows = load_jsonl(predictions)
    expected = [(v, case["caseId"]) for v in "ABC" for case in dev]
    if [(r["variant"], r["caseId"]) for r in rows] != expected:
        raise SystemExit("Predições incompletas ou fora do conjunto dev.")
    if not live:
        for row in rows:
            row.pop("latencyMs", None)
        predictions.write_text("".join(json.dumps(row) + "\n" for row in rows))

    summary = run_evaluation(
        cases, predictions, split_filter="dev", scenarios_path=Path("evals/scenarios.json")
    )
    meta = summary["metadata"]
    if not live:
        meta.pop("generatedAtUtc")
    scope = (
        "Dados fictícios e Java simulado. A usa regras, "
        "B acrescenta busca textual em PostgreSQL real. "
    )
    scope += (
        f"C usa Ollama local ({MODEL}) para intenção, com falhas simuladas nos cenários previstos."
        if live
        else "C usa replay sintético. Nenhum modelo real foi avaliado. "
        "Latência e horário omitidos para reprodução determinística."
    )
    meta.update(
        casesFile="evals/cases.jsonl",
        scenariosFile="evals/scenarios.json",
        datasetHashScope="Linhas dev serializadas em JSONL UTF-8",
        predictionsFile=None,
        scope=scope,
        javaSimulated=True,
        cMode="live" if live else "replay",
        macroF1StatisticalNote="Amostra de desenvolvimento. Sem estimativa de generalização.",
    )
    out = Path("evals/results") / f"dev-{mode}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    (out / "report.md").write_text(render_markdown(summary))
    print(scope, f"\n{out}/summary.json e {out}/report.md")
    if live and meta["liveEvaluationStatus"] != "EVALUATED":
        raise SystemExit("Live sem inferência real bem-sucedida. Confira o Ollama e o relatório.")
    check_regression(summary, live)
    print(
        "Verificação de regressão concluída. Não é aprovação: "
        f"overallApproved={summary['overallApproved']}."
    )
    return 0


def check_regression(summary: dict[str, Any], live: bool) -> None:
    """Reprova qualquer gate falso, menos as omissões já conhecidas do replay sintético."""
    for variant, data in summary["byVariant"].items():
        overall = data["overall"]
        known = REPLAY_OMISSIONS if variant == "C" and not live else set()
        omitted = {(x["caseId"], x["field"]) for x in overall["omittedValues"]}
        if omitted != known:
            raise SystemExit(f"Omissões de {variant} mudaram: {sorted(omitted ^ known)}.")
        failed = {k for k, v in overall["gates"].items() if v is False} - {"approved", "blocked"}
        if failed - ({"statedValuesPassed"} if known else set()):
            raise SystemExit(
                f"Avaliação bloqueada em {variant}: {sorted(failed)}. Veja o relatório."
            )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["offline", "live"])
    live = parser.parse_args().mode == "live"
    if live:
        require_live()
    with TemporaryDirectory() as directory:
        return evaluate(Path(directory), live)


if __name__ == "__main__":
    raise SystemExit(main())
