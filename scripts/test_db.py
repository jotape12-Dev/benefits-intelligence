"""Testes que exigem PostgreSQL com pgvector, em banco temporário e limpo.

Sobe um contêiner descartável (o mesmo de `make eval-offline`), aplica as
migrações do zero dentro dos testes e remove o contêiner ao terminar.
Cobre integração PostgreSQL, migrações, vigência e paridade API x executor.
"""

import os
import subprocess
import sys

from evals.dev import postgres

TARGETS = [
    "tests/integration/test_retrieval_postgres.py",
    "tests/integration/test_m3_boundary.py",
    "evals/test_api_parity.py",
]


def main() -> int:
    with postgres() as url:
        env = {**os.environ, "DATABASE_URL": url, "PARITY_DATABASE_URL": url}
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", *TARGETS], env=env
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
