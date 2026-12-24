"""Inicializa a demo pública local. O bootstrap aceita Python 3.9 ou superior."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

ROOT = Path(__file__).resolve().parents[1]
JAVA_URL = "https://github.com/jotape12-Dev/beneficios-api.git"
JAVA_REF = "255ae57b5ef345d0ab5d5aac2eca40c20decfc97"


def fail(message: str) -> NoReturn:
    raise SystemExit("Demo interrompida. " + message)


def probe(command: list[str]) -> tuple[bool, str]:
    try:
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        return result.returncode == 0, result.stdout + result.stderr
    except OSError:
        return False, ""


def compose_command() -> list[str]:
    for command in (["docker", "compose"], ["docker-compose"]):
        ok, version = probe(command + ["version", "--short"])
        wait, help_text = probe(command + ["up", "--help"])
        if ok and re.match(r"v?[2-9]\.", version.strip()) and wait and "--wait" in help_text:
            return command
    fail("Falta Docker Compose v2 com up --wait. Instale o plugin ou docker-compose v2.")


def prerequisites() -> tuple[str, list[str]]:
    for executable, instruction in (
        ("git", "Instale Git."),
        ("make", "Instale Make."),
        ("java", "Instale JDK 17 e configure JAVA_HOME/PATH."),
        ("javac", "Instale o JDK completo, incluindo javac."),
        ("docker", "Instale Docker e inicie o daemon."),
    ):
        if not shutil.which(executable):
            fail("Falta " + executable + ". " + instruction)
    python = None
    for candidate in ("python3.15", sys.executable, "python3"):
        ok, version = probe([candidate, "-c", "import sys; print('%s.%s' % sys.version_info[:2])"])
        if ok and version.strip() == "3.15":
            python = shutil.which(candidate) or candidate
            break
    if python is None:
        fail("Falta Python 3.15 com venv/pip. Instale-o e inclua python3.15 no PATH.")
    if not probe([python, "-c", "import venv, ensurepip"])[0]:
        fail("Python 3.15 está sem venv/ensurepip. Instale os módulos de ambiente virtual.")
    for command in ("java", "javac"):
        ok, version = probe([command, "-version"])
        if not ok or not re.search(r'(?:version\s+"|javac\s+)17[.\s"]', version):
            fail("Use JDK 17 para java e javac. Ajuste JAVA_HOME/PATH.")
    compose = compose_command()
    if not probe(["docker", "info"])[0]:
        fail("Docker não está acessível. Inicie o daemon e confira docker context/DOCKER_HOST.")
    print("Pré-requisitos OK. Python 3.15, JDK 17, Git, Make e Docker Compose v2.", flush=True)
    return python, compose


def run(command: list[str], env: dict[str, str] | None = None) -> None:
    subprocess.run(command, cwd=ROOT, env=env, check=True)


def prepare_java() -> Path:
    clone = ROOT / ".local" / "java"
    clone.parent.mkdir(exist_ok=True)
    if not clone.exists():
        run(
            [
                "git",
                "clone",
                "--no-checkout",
                "--depth",
                "1",
                "--branch",
                "main",
                JAVA_URL,
                str(clone),
            ]
        )
    elif not (clone / ".git").is_dir():
        fail(
            ".local/java já existe sem ser clone Git. Preserve-o e escolha outro checkout da demo."
        )
    else:
        remote = subprocess.check_output(
            ["git", "-C", str(clone), "remote", "get-url", "origin"], text=True
        ).strip()
        if remote != JAVA_URL:
            fail(".local/java tem origem diferente do repositório público esperado.")
    run(["git", "-C", str(clone), "fetch", "--depth", "1", "origin", JAVA_REF])
    run(
        [
            "git",
            "-C",
            str(clone),
            "cat-file",
            "-e",
            JAVA_REF + ":src/main/resources/db/migration/V9__purchase_attempt_evidence.sql",
        ]
    )
    print("Java da main fixado em " + JAVA_REF, flush=True)
    return clone


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--down",
        action="store_true",
        help="Derruba somente a stack deste checkout, preservando volumes.",
    )
    parser.add_argument(
        "--ciclo",
        action="store_true",
        help="Recusas no Java local viram alerta no painel, em dataset separado do da demo.",
    )
    args = parser.parse_args()
    os.chdir(ROOT)
    env = dict(
        os.environ,
        JAVA_API_REF=JAVA_REF,
        JAVA_DATASET=os.environ.get("CICLO_DATASET", "ciclo") if args.ciclo else "demo",
        AI_MODE="rules",
        ENABLE_LOCAL_LIVE_MODEL="false",
        LIVE_EXPLANATION="false",
        APP_ENV="local",
    )
    if args.down:
        compose_command()
        run(["make", "down"], env)
        return
    python, compose = prerequisites()
    clone = prepare_java()
    env["JAVA_API_CLONE"] = str(clone)
    env["PATH"] = str(Path(python).parent) + os.pathsep + env.get("PATH", "")
    run(["make", "install", "PYTHON=" + python], env)
    target = "demo-ciclo-full" if args.ciclo else "demo-full"
    run(["make", target, "COMPOSE=" + " ".join(compose)], env)
    print("Demo conferida em modo regras, sem Ollama.")
    print("Painel http://127.0.0.1:" + env.get("API_PORT", "18000") + "/ops")
    print("Para derrubar preservando os volumes: python3 scripts/demo_local.py --down")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        fail(
            f"Etapa falhou (código {error.returncode}). Confira a saída acima. "
            "Para derrubar: python3 scripts/demo_local.py --down"
        )
