#!/usr/bin/env python3
"""Gerador determinístico de relatos e rótulos independentes M6 (SPEC §8).

Preserva 100% intacto fixtures/m5/aggregates.jsonl (SHA-256 66e4ee60...).
Produz em fixtures/m6/:
- reports.jsonl (entrada limpa sem rótulos/episódio; estende fixtures/m5/reports.jsonl para cobrir as 6 classes)
- reports_labels.jsonl (ARQUIVO SEPARADO com classe, unidade inequívoca, episodeId e split dev/test)
- report_pairs_labels.jsonl (ARQUIVO SEPARADO com >= 60 pares DUPLICATE/SAME_EPISODE/DIFFERENT)
- MANIFEST.json (contagens, SHA-256 e referência ao aggregates.jsonl intacto)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

EXPECTED_M5_AGGREGATES_SHA256 = "66e4ee60c66ab57c9a9fc1242928c0fd16fa5bf3b81754cb3691f6508a472695"
CLASSES = ("aceitacao", "terminal", "categoria", "cadastro", "acesso", "outros")


def _classify_m5_report(rep: dict[str, Any]) -> tuple[str, str]:
    """Classifica os relatos herdados de M5 em uma das 6 classes + tipo de ambiguidade."""
    txt = rep["text"].lower()
    mid = rep.get("merchantId")
    nb = rep.get("neighborhoodHint")
    if mid is None and nb is not None:
        amb = "AMBIGUOUS_NAME"
    elif mid is None:
        amb = "NO_UNIT"
    else:
        amb = "UNAMBIGUOUS"

    if "maquininha" in txt or "terminal travado" in txt or "erro de comunicação" in txt:
        return "terminal", amb
    if "recusou por categoria" in txt:
        return "categoria", amb
    if "portas fechadas" in txt:
        return "cadastro", amb
    if "não aceitou" in txt or "aceitava meu benefício" in txt:
        return "aceitacao", amb
    return "outros", amb


def _episode_for_m5_report(rep: dict[str, Any], cls: str, amb: str) -> str:
    day = rep["reportedAtUtc"][:10]
    if amb == "AMBIGUOUS_NAME":
        return f"EP-M6-AMB-{day}-{rep.get('neighborhoodHint', 'X').replace(' ', '_')}"
    if amb == "NO_UNIT":
        return f"EP-M6-NOUNIT-{rep['reportId']}"
    return f"EP-M6-{cls.upper()}-{rep['merchantId'][:8]}-{day}"


def generate_m6_dataset(
    seed: int,
    m5_dir: Path,
    out_dir: Path,
) -> dict[str, Any]:
    rng = random.Random(seed + 6000)
    out_dir.mkdir(parents=True, exist_ok=True)

    m5_manifest = json.loads((m5_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    agg_sha = m5_manifest["sha256"]["aggregates.jsonl"]
    if agg_sha != EXPECTED_M5_AGGREGATES_SHA256:
        raise RuntimeError(
            f"SHA-256 de fixtures/m5/aggregates.jsonl divergiu! esperado={EXPECTED_M5_AGGREGATES_SHA256} obtido={agg_sha}"
        )

    units = json.loads((m5_dir / "units.json").read_text(encoding="utf-8"))
    m5_reports = [
        json.loads(line)
        for line in (m5_dir / "reports.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    reports: list[dict[str, Any]] = []
    labels_by_id: dict[str, dict[str, Any]] = {}

    # 1. Incorporar todos os 98 relatos de M5 com rótulos separados
    for rep in m5_reports:
        cls, amb = _classify_m5_report(rep)
        ep_id = _episode_for_m5_report(rep, cls, amb)
        reports.append(rep)
        labels_by_id[rep["reportId"]] = {
            "reportId": rep["reportId"],
            "episodeId": ep_id,
            "expectedClass": cls,
            "expectedMerchantId": rep["merchantId"] if amb == "UNAMBIGUOUS" else None,
            "ambiguityType": amb,
        }

    seq = len(m5_reports)

    def add_report(
        ts: str,
        unit: dict[str, Any] | None,
        nb_hint: str | None,
        text: str,
        ep_id: str,
        cls: str,
        amb: str,
    ) -> str:
        nonlocal seq
        seq += 1
        rid = f"REP-{seq:05d}"
        reports.append(
            {
                "reportId": rid,
                "reportedAtUtc": ts,
                "merchantId": unit["merchantId"] if (unit and amb == "UNAMBIGUOUS") else None,
                "neighborhoodHint": nb_hint if nb_hint is not None else (unit["neighborhood"] if unit else None),
                "text": text,
                "locale": "pt-BR",
            }
        )
        labels_by_id[rid] = {
            "reportId": rid,
            "episodeId": ep_id,
            "expectedClass": cls,
            "expectedMerchantId": unit["merchantId"] if (unit and amb == "UNAMBIGUOUS") else None,
            "ambiguityType": amb,
        }
        return rid

    # 2. Ampliar relatos cobrindo equilibradamente todas as 6 classes + episódios com paráfrases e duplicatas copiadas
    # Classe 'aceitacao' (recusa de aceitação / loja diz não aceitar o benefício apesar de constar na rede)
    aceit_specs = [
        (units[9], "2026-10-07", "EP-M6-ACEIT-01", [
            "O caixa de {name} disse que não está aceitando o cartão de benefícios hoje.",
            "Fui almoçar em {name} e avisaram que suspenderam a aceitação do benefício.",
            "O caixa de {name} disse que não está aceitando o cartão de benefícios hoje.",  # duplicata copiada
        ]),
        (units[11], "2026-10-20", "EP-M6-ACEIT-02", [
            "Em {name} falaram que não aceitam mais esse cartão mesmo estando na lista.",
            "Tentei pagar em {name} mas o atendente recusou o cartão de benefício.",
        ]),
        (units[39], "2026-11-08", "EP-M6-ACEIT-03", [
            "No mercado {name} disseram que o benefício não passa no caixa deles.",
            "No mercado {name} disseram que o benefício não passa no caixa deles.",  # duplicata copiada
            "Atendente em {name} informou que não aceitam cartão alimentação no momento.",
        ]),
        (units[41], "2026-11-24", "EP-M6-ACEIT-04", [
            "Fui comprar em {name} e não aceitaram o cartão de benefício.",
            "Cheguei no caixa de {name} e me falaram que pararam de aceitar o cartão.",
        ]),
        (units[13], "2026-12-03", "EP-M6-ACEIT-05", [
            "O estabelecimento {name} recusou meu cartão dizendo que não é credenciado.",
            "O estabelecimento {name} recusou meu cartão dizendo que não é credenciado.",  # duplicata copiada
        ]),
        (units[43], "2026-12-06", "EP-M6-ACEIT-06", [
            "Em {name} não quiseram passar meu benefício no caixa.",
            "Recusaram o benefício no pagamento em {name} hoje de manhã.",
        ]),
    ]
    for unit, day, ep_id, texts in aceit_specs:
        for idx, tmpl in enumerate(texts):
            add_report(
                f"{day}T15:{10 + idx * 4:02d}:00Z",
                unit,
                unit["neighborhood"],
                tmpl.format(name=unit["name"]),
                ep_id,
                "aceitacao",
                "UNAMBIGUOUS",
            )

    # Classe 'acesso' (problemas de login/app/sessão/código de confirmação na hora de pagar)
    acesso_specs = [
        (units[15], "2026-10-09", "EP-M6-ACESSO-01", [
            "Não consegui abrir o app para ver o código de confirmação em {name}, sessão expirou.",
            "App pediu login de novo na fila de {name} e não carregou meu saldo.",
            "Não consegui abrir o app para ver o código de confirmação em {name}, sessão expirou.",
        ]),
        (units[17], "2026-10-23", "EP-M6-ACESSO-02", [
            "Fui confirmar a compra em {name} mas o aplicativo não abria a tela de login.",
            "Erro de autenticação no app quando tentei consultar a carteira em {name}.",
        ]),
        (units[45], "2026-11-10", "EP-M6-ACESSO-03", [
            "Minha conta deslogou sozinha na hora do pagamento em {name}.",
            "Minha conta deslogou sozinha na hora do pagamento em {name}.",
            "Não consegui acessar minha conta no aplicativo dentro de {name}.",
        ]),
        (units[47], "2026-11-28", "EP-M6-ACESSO-04", [
            "O aplicativo ficou pedindo senha repetidamente no caixa de {name}.",
            "Sem acesso à conta no app ao tentar pagar em {name}.",
        ]),
        (units[19], "2026-12-05", "EP-M6-ACESSO-05", [
            "A tela de confirmação não carregou após o login em {name}.",
            "Erro ao entrar no aplicativo para gerar o código em {name}.",
        ]),
        (units[49], "2026-12-10", "EP-M6-ACESSO-06", [
            "Não consegui logar no app para verificar meu saldo em {name}.",
            "Não consegui logar no app para verificar meu saldo em {name}.",
        ]),
    ]
    for unit, day, ep_id, texts in acesso_specs:
        for idx, tmpl in enumerate(texts):
            add_report(
                f"{day}T16:{10 + idx * 3:02d}:00Z",
                unit,
                unit["neighborhood"],
                tmpl.format(name=unit["name"]),
                ep_id,
                "acesso",
                "UNAMBIGUOUS",
            )

    # Classe 'cadastro' (endereço/horário/nome desatualizado no mapa)
    cad_specs = [
        (units[21], "2026-10-11", "EP-M6-CAD-01", [
            "O endereço de {name} no mapa está errado, a loja mudou de rua.",
            "Fui até {name} pelo endereço cadastrado mas o ponto está fechado para reforma.",
        ]),
        (units[51], "2026-11-14", "EP-M6-CAD-02", [
            "O horário de {name} no app diz aberto até 20h mas fecham às 17h.",
            "O horário de {name} no app diz aberto até 20h mas fecham às 17h.",
        ]),
        (units[22], "2026-12-07", "EP-M6-CAD-03", [
            "Cadastro de {name} mostra categoria errada no aplicativo.",
            "As informações de horário de funcionamento de {name} estão desatualizadas.",
        ]),
    ]
    for unit, day, ep_id, texts in cad_specs:
        for idx, tmpl in enumerate(texts):
            add_report(
                f"{day}T17:{10 + idx * 5:02d}:00Z",
                unit,
                unit["neighborhood"],
                tmpl.format(name=unit["name"]),
                ep_id,
                "cadastro",
                "UNAMBIGUOUS",
            )

    # Classe 'outros' (dúvidas gerais / ruído extra + sem unidade)
    outros_specs = [
        (None, None, "2026-10-13", "EP-M6-OUTROS-01", "NO_UNIT", [
            "Como faço para consultar meu extrato do mês passado?",
            "Quero saber quando cai o próximo crédito mensal.",
        ]),
        (None, None, "2026-11-19", "EP-M6-OUTROS-02", "NO_UNIT", [
            "Onde vejo a lista de estabelecimentos do meu bairro?",
            "Onde vejo a lista de estabelecimentos do meu bairro?",
        ]),
        (units[0], "Bairro Aurora", "2026-11-29", "EP-M6-OUTROS-03", "UNAMBIGUOUS", [
            "Atendimento muito lento no caixa de {name} hoje.",
        ]),
        (units[1], "Bairro Aurora", "2026-11-29", "EP-M6-OUTROS-04", "UNAMBIGUOUS", [
            "Atendimento muito lento no caixa de {name} hoje.",  # unidade parecida diferente!
        ]),
        (units[30], "Parque Cedro", "2026-12-04", "EP-M6-TERM-SIM-01", "UNAMBIGUOUS", [
            "A maquininha travou em {name} agora no almoço.",
        ]),
        (units[31], "Parque Cedro", "2026-12-04", "EP-M6-TERM-SIM-02", "UNAMBIGUOUS", [
            "A maquininha travou em {name} agora no almoço.",  # unidade parecida diferente!
        ]),
    ]
    for unit, nb, day, ep_id, amb, texts in outros_specs:
        cls = "terminal" if "TERM" in ep_id else "outros"
        for idx, tmpl in enumerate(texts):
            add_report(
                f"{day}T15:{20 + idx * 4:02d}:00Z",
                unit,
                nb,
                tmpl.format(name=unit["name"]) if unit else tmpl,
                ep_id,
                cls,
                amb,
            )

    # 3. Split determinístico dev (40%) / test (60%) estritamente por episodeId, estratificado por classe
    ep_to_rids: dict[str, list[str]] = defaultdict(list)
    ep_to_class: dict[str, str] = {}
    for rid, lbl in labels_by_id.items():
        ep = lbl["episodeId"]
        ep_to_rids[ep].append(rid)
        ep_to_class[ep] = lbl["expectedClass"]

    ep_split: dict[str, str] = {}
    for cls in CLASSES:
        cls_eps = sorted(ep for ep, c in ep_to_class.items() if c == cls)
        rng.shuffle(cls_eps)
        n_dev = max(1, int(round(len(cls_eps) * 0.40)))
        for idx, ep in enumerate(cls_eps):
            ep_split[ep] = "dev" if idx < n_dev else "test"

    # Garantir que pares de unidades de nome parecido (0 vs 1 e 30 vs 31) fiquem no mesmo split para testar pares DIFFERENT
    ep_split["EP-M6-OUTROS-04"] = ep_split["EP-M6-OUTROS-03"]
    ep_split["EP-M6-TERM-SIM-02"] = ep_split["EP-M6-TERM-SIM-01"]

    for lbl in labels_by_id.values():
        lbl["split"] = ep_split[lbl["episodeId"]]

    # 4. Construir >= 60 pares rotulados (DUPLICATE, SAME_EPISODE, DIFFERENT) estritamente dentro de cada split
    rep_by_id = {r["reportId"]: r for r in reports}
    pairs: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, str]] = set()
    pair_seq = 0

    def add_pair(r1: str, r2: str, relation: str, pair_cat: str) -> None:
        nonlocal pair_seq
        if r1 == r2:
            return
        a, b = (r1, r2) if r1 < r2 else (r2, r1)
        if (a, b) in seen_pairs:
            return
        s1 = labels_by_id[a]["split"]
        s2 = labels_by_id[b]["split"]
        if s1 != s2:
            return
        seen_pairs.add((a, b))
        pair_seq += 1
        pairs.append(
            {
                "pairId": f"PAIR-{pair_seq:04d}",
                "reportIdA": a,
                "reportIdB": b,
                "split": s1,
                "relation": relation,
                "pairCategory": pair_cat,
            }
        )

    # (a) Pares DUPLICATE e SAME_EPISODE dentro do mesmo episódio
    for ep, rids in sorted(ep_to_rids.items()):
        rids_sorted = sorted(rids)
        if len(rids_sorted) < 2:
            continue
        for i in range(len(rids_sorted)):
            for j in range(i + 1, min(len(rids_sorted), i + 4)):
                ra, rb = rids_sorted[i], rids_sorted[j]
                if rep_by_id[ra]["text"] == rep_by_id[rb]["text"]:
                    add_pair(ra, rb, "DUPLICATE", "copied_duplicate")
                else:
                    add_pair(ra, rb, "SAME_EPISODE", "same_episode_paraphrase")

    # (b) Pares DIFFERENT de alto valor: unidades de nome parecido no mesmo bairro
    sim_u0 = [r["reportId"] for r in reports if r["merchantId"] == units[0]["merchantId"]]
    sim_u1 = [r["reportId"] for r in reports if r["merchantId"] == units[1]["merchantId"]]
    for ra in sim_u0:
        for rb in sim_u1:
            add_pair(ra, rb, "DIFFERENT", "similar_name_different_unit")

    sim_u30 = [r["reportId"] for r in reports if r["merchantId"] == units[30]["merchantId"]]
    sim_u31 = [r["reportId"] for r in reports if r["merchantId"] == units[31]["merchantId"]]
    for ra in sim_u30:
        for rb in sim_u31:
            add_pair(ra, rb, "DIFFERENT", "similar_name_different_unit")

    # (c) Pares DIFFERENT envolvendo relatos sem unidade e relatos ambíguos
    for split_name in ("dev", "test"):
        split_rids = sorted(rid for rid, lbl in labels_by_id.items() if lbl["split"] == split_name)
        no_unit_rids = [rid for rid in split_rids if labels_by_id[rid]["ambiguityType"] == "NO_UNIT"]
        amb_rids = [rid for rid in split_rids if labels_by_id[rid]["ambiguityType"] == "AMBIGUOUS_NAME"]
        unamb_rids = [rid for rid in split_rids if labels_by_id[rid]["ambiguityType"] == "UNAMBIGUOUS"]

        for idx, ra in enumerate(no_unit_rids):
            if unamb_rids:
                rb = unamb_rids[(idx * 3) % len(unamb_rids)]
                add_pair(ra, rb, "DIFFERENT", "no_unit_different")
        for idx, ra in enumerate(amb_rids):
            if unamb_rids:
                rb = unamb_rids[(idx * 5 + 1) % len(unamb_rids)]
                add_pair(ra, rb, "DIFFERENT", "similar_name_different_unit")

        # (d) Pares DIFFERENT de unidades/períodos distintos para balancear
        rng.shuffle(unamb_rids)
        added_diff = 0
        for i in range(len(unamb_rids)):
            for j in range(i + 1, len(unamb_rids)):
                ra, rb = unamb_rids[i], unamb_rids[j]
                if labels_by_id[ra]["episodeId"] != labels_by_id[rb]["episodeId"]:
                    add_pair(ra, rb, "DIFFERENT", "different_unit_or_period")
                    added_diff += 1
                    break
            if added_diff >= 18:
                break

    reports.sort(key=lambda r: (r["reportedAtUtc"], r["reportId"]))
    ordered_labels = [labels_by_id[r["reportId"]] for r in reports]

    rep_path = out_dir / "reports.jsonl"
    lbl_path = out_dir / "reports_labels.jsonl"
    pairs_path = out_dir / "report_pairs_labels.jsonl"

    rep_path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) for r in reports) + "\n",
        encoding="utf-8",
    )
    lbl_path.write_text(
        "\n".join(json.dumps(l, ensure_ascii=False, separators=(",", ":")) for l in ordered_labels) + "\n",
        encoding="utf-8",
    )
    pairs_path.write_text(
        "\n".join(json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in pairs) + "\n",
        encoding="utf-8",
    )

    def sha256_file(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    class_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    amb_counts: Counter[str] = Counter()
    for l in ordered_labels:
        class_by_split[l["split"]][l["expectedClass"]] += 1
        amb_counts[l["ambiguityType"]] += 1

    pair_rel_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    pair_cat_counts: Counter[str] = Counter()
    for p in pairs:
        pair_rel_by_split[p["split"]][p["relation"]] += 1
        pair_cat_counts[p["pairCategory"]] += 1

    manifest = {
        "datasetVersion": "1.0.0",
        "seed": seed,
        "m5AggregatesSha256Preserved": agg_sha,
        "counts": {
            "reportsTotal": len(reports),
            "reportsFromM5": len(m5_reports),
            "reportsAddedForM6": len(reports) - len(m5_reports),
            "splits": {
                "dev": sum(class_by_split["dev"].values()),
                "test": sum(class_by_split["test"].values()),
            },
            "classesBySplit": {s: dict(sorted(class_by_split[s].items())) for s in ("dev", "test")},
            "ambiguityTypes": dict(sorted(amb_counts.items())),
            "pairsTotal": len(pairs),
            "pairsBySplitAndRelation": {s: dict(sorted(pair_rel_by_split[s].items())) for s in ("dev", "test")},
            "pairsByCategory": dict(sorted(pair_cat_counts.items())),
        },
        "sha256": {
            "reports.jsonl": sha256_file(rep_path),
            "reports_labels.jsonl": sha256_file(lbl_path),
            "report_pairs_labels.jsonl": sha256_file(pairs_path),
        },
    }
    (out_dir / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera relatos e rótulos independentes M6.")
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument("--m5-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m5")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m6")
    args = parser.parse_args()

    manifest = generate_m6_dataset(seed=args.seed, m5_dir=args.m5_dir, out_dir=args.out_dir)
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
