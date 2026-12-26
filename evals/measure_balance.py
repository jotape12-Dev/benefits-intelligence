"""EXPERIMENTO: compara quem reconhece a pergunta sobre o próprio saldo.

Entrada: JSONL, uma frase por linha: {"question": "...", "label": "..."}.
  label   PROPRIO = deve mostrar o extrato. Qualquer outro texto = não deve mostrar, e é
          contado à parte (sugestão: TERCEIRO, FORA, OUTRO).
  id      opcional; sem ele, vale o número da linha.
Uso: python -m evals.measure_balance frases.jsonl --live [--out linhas.jsonl] [--show-errors]
Sem --live mede só a regra. As frases só aparecem na tela com --show-errors.
"""

import argparse
import json
import math
import sys
from pathlib import Path
from time import perf_counter
from typing import Any

from app.ai import LiveModelClient, ModelClient, ModelClientError, OllamaLocalTransport
from app.ai.balance_model import OWN_LABEL
from app.ai.guardrails import balance_label
from app.ai.intent import explicitly_out_of_scope
from app.domain.balance_question import BalanceQuestion, balance_question
from app.domain.input import SensitiveInput
from app.domain.orchestrator import OUTSIDE

POSITIVE = "PROPRIO"
STRATEGIES = {
    "regra": "regra atual",
    "modelo": "modelo em todas",
    "combinado": "regra mostra; na dúvida (GUIDE), modelo",
    "uniao": "regra mostra; no resto, modelo",
}


def wilson(hits: int, total: int) -> str:
    z, p = 1.96, hits / total
    middle, base = p + z * z / (2 * total), 1 + z * z / total
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    low, high = max((middle - half) / base, 0), min((middle + half) / base, 1)
    return f"{hits}/{total} ({low:.0%} a {high:.0%})"


def percentile(values: list[float], q: float) -> float:
    return sorted(values)[math.ceil(q * len(values)) - 1]


def load(path: Path) -> list[dict[str, str]]:
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            row = json.loads(line)
            if not row.get("question") or not row.get("label"):
                raise SystemExit(f"Linha {number}: faltam question ou label.")
            rows.append({"id": str(number), **row})
    if not rows:
        raise SystemExit("Arquivo sem frases.")
    return rows


def decide(question: str, model: ModelClient | None, timeout_ms: int) -> dict[str, Any]:
    start = perf_counter()
    rule = balance_question(question)
    refused = bool(OUTSIDE.search(question)) or explicitly_out_of_scope(question)
    rule_ms = (perf_counter() - start) * 1000
    own = rule == BalanceQuestion.OWN and not refused
    result: dict[str, Any] = {"rule": rule.value if rule else None, "refused": refused}
    label, failure, model_ms = None, None, 0.0
    if model is not None and not refused:
        start = perf_counter()
        try:
            label = balance_label(question, model_client=model, timeout_ms=timeout_ms)
        except SensitiveInput:
            failure = "sensitive_input"
        except ModelClientError as exc:
            failure = exc.reason_code
        except ValueError:
            failure = "invalid_label"
        model_ms = (perf_counter() - start) * 1000
    # Como no produto: se o modelo falha, vale a regra.
    says = own if label is None else label == OWN_LABEL
    guide = rule == BalanceQuestion.GUIDE
    asks = {"regra": False, "modelo": True, "combinado": guide, "uniao": not own}
    shows = {
        "regra": own,
        "modelo": says,
        "combinado": own or (guide and says),
        "uniao": own or says,
    }
    result |= {"model": label, "failure": failure, "modelMs": round(model_ms, 1), "shows": shows}
    result["asks"] = {k: v and not refused for k, v in asks.items()}
    result["ms"] = {k: rule_ms + (model_ms if v else 0) for k, v in asks.items()}
    return result


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("path", type=Path)
    parser.add_argument("--live", action="store_true", help="Usar o Ollama local")
    parser.add_argument("--out", type=Path, help="Resultado por frase (id e rótulos, sem o texto)")
    parser.add_argument("--show-errors", action="store_true", help="Imprimir as frases erradas")
    parser.add_argument("--timeout-ms", type=int, default=6500)
    args = parser.parse_args()
    rows = load(args.path)
    model = None
    if args.live:
        name = "qwen2.5:7b-instruct"
        model = LiveModelClient(
            model_name=name, local_authorized=True, transport=OllamaLocalTransport(model=name)
        )
        start = perf_counter()
        try:
            balance_label("meu saldo caiu", model_client=model, timeout_ms=120_000)
        except ModelClientError as exc:
            raise SystemExit(f"Modelo indisponível: {exc}") from exc
        print(
            f"Primeira chamada (carga do modelo, fora das medidas): {perf_counter() - start:.1f} s"
        )
    done = []
    for row in rows:
        done.append(
            {"id": row["id"], "label": row["label"]}
            | decide(row["question"], model, args.timeout_ms)
        )
        if len(done) % 50 == 0:
            print(f"{len(done)}/{len(rows)}", file=sys.stderr)
    labels = sorted({r["label"] for r in rows}, key=lambda name: (name != POSITIVE, name))
    print(f"{len(rows)} frases. Mostrou o extrato (Wilson 95%):")
    for key, title in STRATEGIES.items():
        if key != "regra" and model is None:
            continue
        print(f"\n{key}: {title}")
        for label in labels:
            group = [r for r in done if r["label"] == label]
            hits = sum(r["shows"][key] for r in group)
            meaning = "certo" if label == POSITIVE else "errado"
            print(f"  {label} ({meaning}): {wilson(hits, len(group))}")
        times = [r["ms"][key] for r in done]
        sent = sum(r["asks"][key] for r in done)
        print(
            f"  ms p50 {percentile(times, 0.5):.1f}, p95 {percentile(times, 0.95):.1f}; "
            f"foram ao modelo {sent}/{len(rows)}"
        )
    if model is not None:
        calls = [float(str(r["modelMs"])) for r in done if not r["refused"]]
        failures = [r["failure"] for r in done if r["failure"]]
        print(
            f"\nChamada ao modelo: p50 {percentile(calls, 0.5):.0f} ms, "
            f"p95 {percentile(calls, 0.95):.0f} ms, máx. {max(calls):.0f} ms; "
            f"falhas: {len(failures)} {sorted(set(map(str, failures)))}"
        )
    if args.show_errors:
        for row, r in zip(rows, done, strict=True):
            wrong = [k for k, v in r["shows"].items() if v != (row["label"] == POSITIVE)]
            if wrong:
                print(
                    f"{r['id']} {row['label']} regra={r['rule']} modelo={r['model']} "
                    f"erram={','.join(wrong)}: {row['question']}"
                )
    if args.out:
        args.out.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in done), "utf-8"
        )


if __name__ == "__main__":
    main()
