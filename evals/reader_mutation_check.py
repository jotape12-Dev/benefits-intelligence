"""Prova de que os testes do leitor Java percebem afrouxamento (sem Docker, sem rede).

Aplica uma mutação por vez a uma cópia temporária do código e roda só a suíte do leitor. Cada
mutação precisa ser reprovada por asserção (código 1 do pytest). O código sem mutação precisa
passar. Nada é gravado no repositório.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
TESTS = ["tests/unit/test_java_tolerance.py", "tests/unit/test_java_http.py"]
READER = "app/integrations/java_http.py"
RULES = "app/domain/rules.py"
DIAGNOSIS = "app/diagnosis.py"
# nome: (arquivo, trecho único, substituto)
MUTATIONS: dict[str, tuple[str, str, str]] = {
    "volta a recusar campo novo": (READER, 'extra="ignore"', 'extra="forbid"'),
    "valor sem validação": (READER, "amount_cents: Cents", "amount_cents: int"),
    "valor opcional": (READER, "amount_cents: Cents", "amount_cents: Cents | None = None"),
    "moeda livre": (READER, 'currency: Literal["BRL"]', "currency: str"),
    "saldo sem mínimo": (
        READER,
        "available_cents_at_decision: StrictInt | None = Field(ge=0)",
        "available_cents_at_decision: int | None",
    ),
    "saldo aceito com qualquer motivo": (
        READER,
        "self.reason_code != Reason.INSUFFICIENT_FUNDS or event.type",
        "event.type",
    ),
    "estado novo vira desconhecido": (
        READER,
        "    status: Status\n    reason_code: ReasonCode\n"
        "    occurred_at: AwareDatetime\n    amount",
        "    status: Status | Code\n    reason_code: ReasonCode\n"
        "    occurred_at: AwareDatetime\n    amount",
    ),
    "estado não confere com o evento": (READER, "event.status != self.status or ", ""),
    "motivo não confere com o evento": (
        READER,
        "event.status != self.status or event.reason_code != self.reason_code",
        "event.status != self.status",
    ),
    "motivos novos tratados como iguais": (
        READER,
        "event.reason_code != self.reason_code:",
        "(event.reason_code != self.reason_code and not _unrecognized(event.reason_code)):",
    ),
    "motivo ausente aceito": (
        READER,
        "    reason_code: ReasonCode\n    occurred_at: AwareDatetime\n    amount",
        "    reason_code: ReasonCode = None\n    occurred_at: AwareDatetime\n    amount",
    ),
    "código em texto livre": (READER, 'pattern=r"^[A-Z][A-Z0-9_]*$"', 'pattern=r"."'),
    "id da tentativa não conferido": (READER, "self.attempt_id != key\n            or ", ""),
    "contagem de eventos ignorada": (READER, "or len(self.events) != self.version\n", "\n"),
    "sequência de eventos ignorada": (
        READER,
        "or any(e.sequence != i for i, e in enumerate(self.events, 1))",
        "",
    ),
    "limite da página ignorado": (READER, "len(listing.items) > limit", "False"),
    "projeção sem motivo exato": (
        READER,
        "or self.reason_code != Reason.CONFIRMATION_EXPIRED\n",
        "\n",
    ),
    "falha de confirmação com motivo trocado": (
        READER,
        "elif last.reason_code != failure:",
        "elif False:",
    ),
    "titular lido do corpo": (
        READER,
        "return verified_subject(token), response.content",
        'return str(response.json().get("uid", verified_subject(token))), response.content',
    ),
    "motivo novo vira saldo insuficiente": (
        READER,
        "None if unrecognized else self.reason_code",
        "Reason.INSUFFICIENT_FUNDS if unrecognized else self.reason_code",
    ),
    "motivo novo não é sinalizado": (
        READER,
        '"reasonUnrecognized": unrecognized',
        '"reasonUnrecognized": False',
    ),
    "categoria nova vira refeição": (
        READER,
        "CATEGORY.get(self.accepted_category)",
        'CATEGORY.get(self.accepted_category, "refeição")',
    ),
    "divergência sem aviso": (READER, "    if count:\n", "    if False:\n"),
    "aviso ignora motivo novo em evento": (
        READER,
        "_unrecognized(e.reason_code) for e in self.events",
        "False for _ in self.events",
    ),
    "saldo aceito fora da decisão": (READER, ' or event.type != "DECIDED"', ""),
    "projeção de qualquer estado": (
        READER,
        "self.status != Status.EXPIRED\n                or ",
        "",
    ),
    "projeção sobre qualquer evento": (
        READER,
        "or event.status != Status.PENDING_CONFIRMATION\n",
        "\n",
    ),
    "projeção antes do prazo": (READER, "or self.pending_expires_at > self.as_of\n", "\n"),
    "projeção sem prazo": (
        READER,
        "or not self.pending_expires_at\n                or self.pending_expires_at >",
        "or (self.pending_expires_at or self.as_of) >",
    ),
    "estado de evento livre": (
        READER,
        "    ]\n    status: Status\n",
        "    ]\n    status: str\n",
    ),
    "loja sem formato": (READER, "merchant_id: UUID", "merchant_id: str"),
    "id de evento sem formato": (READER, "event_id: UUID", "event_id: str"),
    "sequência convertida": (READER, "sequence: StrictInt", "sequence: int"),
    "versão convertida": (READER, "version: StrictInt", "version: int"),
    "registro do evento sem fuso": (READER, "recorded_at: AwareDatetime", "recorded_at: datetime"),
    "leitura da página sem fuso": (
        READER,
        "max_length=50)\n    as_of: AwareDatetime",
        "max_length=50)\n    as_of: datetime",
    ),
    "cursor sem limite": (
        READER,
        "next_cursor: str | None = Field(min_length=1, max_length=200)",
        "next_cursor: str | None",
    ),
    "estado afirmado com motivo novo": (
        RULES,
        "decision.reason_unrecognized and status != Status.DECLINED",
        "False",
    ),
    "norma citada sem categoria reconhecida": (
        DIAGNOSIS,
        "explained = response.outcome == Outcome.EXPLAINED",
        "explained = True",
    ),
}


def run_suite(mutation: tuple[str, str, str] | None) -> tuple[int, str]:
    with TemporaryDirectory(prefix="bi-reader-mutation-") as directory:
        work = Path(directory)
        for name in ("app", "tests", "contracts", "fixtures", "migrations"):
            shutil.copytree(ROOT / name, work / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "pyproject.toml", work)
        if mutation:
            path, old, new = mutation
            target = work / path
            text = target.read_text(encoding="utf-8")
            if text.count(old) != 1:
                raise SystemExit(f"Trecho de mutação não é único em {path}: {old!r}")
            target.write_text(text.replace(old, new), encoding="utf-8")
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *TESTS],
            cwd=work,
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode, result.stdout[-1500:] + result.stderr[-500:]


def main() -> int:
    code, output = run_suite(None)
    if code:
        print("A suíte reprova sem mutação.\n" + output)
        return 1
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = dict(zip(MUTATIONS, pool.map(run_suite, MUTATIONS.values()), strict=True))
    # Código 1 é teste reprovado. Erro de coleta ou de uso (2 a 5) não prova detecção.
    missed = [name for name, (code, _) in results.items() if code != 1]
    for name, (code, output) in results.items():
        failed = next((x for x in output.splitlines() if x.startswith("FAILED")), "")
        print("detectada" if code == 1 else f"NÃO DETECTADA ({code})", "|", name, "|", failed[:110])
    print(f"{len(results) - len(missed)}/{len(results)} mutações do leitor detectadas.")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
