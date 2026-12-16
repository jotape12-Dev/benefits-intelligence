"""Mede somente classificação no dev-v2, sem simular decisões ou resultados financeiros."""

import argparse
import json
import math
from collections import Counter
from datetime import datetime
from pathlib import Path
from time import monotonic

from app.ai import (
    IntentClass,
    LiveModelClient,
    OllamaLocalTransport,
    classify_intent_with_fallback,
)


def measure(path: Path, live: bool) -> None:
    model = "qwen2.5:7b-instruct"
    client = (
        LiveModelClient(
            model_name=model, local_authorized=True, transport=OllamaLocalTransport(model=model)
        )
        if live
        else None
    )
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if not rows or any(r["split"] != "dev" or r["datasetTrack"] != "dev-intent-v2" for r in rows):
        raise ValueError("Arquivo deve conter apenas dev-intent-v2")
    confusion: Counter[tuple[IntentClass, IntentClass]] = Counter()
    latency = []
    sources: Counter[str] = Counter()
    for row in rows:
        timestamp = datetime.fromisoformat(row["asOfUtc"])

        def clock(now: datetime = timestamp) -> datetime:
            return now

        start = monotonic()
        prediction = classify_intent_with_fallback(
            row["question"], clock=clock, model_client=client, timeout_ms=7950
        )
        latency.append((monotonic() - start) * 1000)
        sources[prediction.fallback_reason or prediction.source] += 1
        expected = IntentClass(row["expectedIntent"])
        confusion[expected, prediction.intent] += 1
        if prediction.intent != expected:
            print(row["caseId"], expected, "->", prediction.intent)
    scores = []
    for cls in IntentClass:
        support = sum(confusion[cls, k] for k in IntentClass)
        predicted = sum(confusion[k, cls] for k in IntentClass)
        if support:
            score = 2 * confusion[cls, cls] / (support + predicted)
            scores.append(score)
            print(cls, f"n={support} F1={score:.6f}")
    print(dict(sources))
    print(f"Macro-F1={sum(scores) / len(scores):.6f}")
    print(f"p95_ms={sorted(latency)[math.ceil(0.95 * len(latency)) - 1]:.2f}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--live", action="store_true", help="Usar Ollama local")
    args = parser.parse_args()
    measure(args.path, args.live)
