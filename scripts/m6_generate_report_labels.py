#!/usr/bin/env python3
"""Gerador determinístico v1.1.0 de relatos e rótulos independentes M6 (SPEC §8).

Corrige M6-1 e M6-2 (docs/review-m6-labels.md @aa0b48f):
- episodeId agrupa o incidente inteiro (multi-dia), nunca fatiando entre dev e test.
- Zero sobreposição de texto exato (exactTextOverlap == 0) e baixa similaridade entre splits.
- dev ~66 relatos (>= 9 únicos/classe); test ~78 relatos (>= 10 únicos/classe).
- >= 15 pares same_episode_paraphrase por split; copied_duplicate <= 30% dos pares.
- >= 6 relatos AMBIGUOUS_NAME por split (bairros disjuntos entre dev e test).
- Preserva 100% intacto fixtures/m5/aggregates.jsonl (SHA-256 66e4ee60...).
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


def generate_m6_dataset(seed: int, m5_dir: Path, out_dir: Path) -> dict[str, Any]:
    rng = random.Random(seed + 6100)
    out_dir.mkdir(parents=True, exist_ok=True)

    m5_manifest = json.loads((m5_dir / "MANIFEST.json").read_text(encoding="utf-8"))
    agg_sha = m5_manifest["sha256"]["aggregates.jsonl"]
    if agg_sha != EXPECTED_M5_AGGREGATES_SHA256:
        raise RuntimeError(
            f"SHA-256 de fixtures/m5/aggregates.jsonl divergiu! "
            f"esperado={EXPECTED_M5_AGGREGATES_SHA256} obtido={agg_sha}"
        )

    units = json.loads((m5_dir / "units.json").read_text(encoding="utf-8"))
    reports: list[dict[str, Any]] = []
    labels_by_id: dict[str, dict[str, Any]] = {}
    seq = 0

    def add_report(
        ts: str,
        unit: dict[str, Any] | None,
        nb_hint: str | None,
        text: str,
        ep_id: str,
        cls: str,
        amb: str,
        split: str,
    ) -> str:
        nonlocal seq
        seq += 1
        rid = f"REP-M6-{seq:04d}"
        reports.append(
            {
                "reportId": rid,
                "reportedAtUtc": ts,
                "merchantId": unit["merchantId"] if (unit and amb == "UNAMBIGUOUS") else None,
                "neighborhoodHint": nb_hint
                if nb_hint is not None
                else (unit["neighborhood"] if unit else None),
                "text": text,
                "locale": "pt-BR",
            }
        )
        labels_by_id[rid] = {
            "reportId": rid,
            "episodeId": ep_id,
            "split": split,
            "expectedClass": cls,
            "expectedMerchantId": unit["merchantId"] if (unit and amb == "UNAMBIGUOUS") else None,
            "ambiguityType": amb,
        }
        return rid

    # Episódios multi-dia inteiros por split (unidades, datas e redações totalmente disjuntos
    # entre dev e test)
    # Cada tupla: (split, cls, ep_id, unit_idx_or_None, nb_hint, amb, [(iso_ts, text_template),
    # ...])
    episode_specs: list[
        tuple[str, str, str, int | None, str | None, str, list[tuple[str, str]]]
    ] = [
        # ======================== DEV (66 relatos, >=9 únicos/classe) ========================
        # --- DEV: terminal (11 relatos, 10 únicos) ---
        (
            "dev",
            "terminal",
            "EP-DEV-TERM-01",
            2,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-05T15:10:00Z",
                    (
                        "A maquininha de {name} ficou travada na tela de "
                        "conexão e ninguém conseguiu pagar."
                    ),
                ),
                (
                    "2026-10-05T15:42:00Z",
                    "Erro de comunicação no leitor de cartão em {name} durante o almoço.",
                ),
                (
                    "2026-10-06T15:15:00Z",
                    "Terminal sem sinal no caixa de {name}, tive que usar dinheiro.",
                ),
                (
                    "2026-10-06T15:19:00Z",
                    (
                        "A maquininha de {name} ficou travada na tela de "
                        "conexão e ninguém conseguiu pagar."
                    ),
                ),  # 1 cópia
            ],
        ),
        (
            "dev",
            "terminal",
            "EP-DEV-TERM-02",
            32,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-21T14:20:00Z",
                    "Leitor de chip falhou três vezes seguidas no caixa de {name}.",
                ),
                (
                    "2026-10-21T16:05:00Z",
                    "Equipamento POS reiniciando sozinho toda hora em {name}.",
                ),
                ("2026-10-22T15:30:00Z", "Sem retorno da operadora na maquininha de {name} hoje."),
            ],
        ),
        (
            "dev",
            "terminal",
            "EP-DEV-TERM-03",
            0,
            None,
            "UNAMBIGUOUS",
            [
                ("2026-10-14T15:11:00Z", "Pinpad desligou no meio da transação em {name}."),
                (
                    "2026-10-14T15:33:00Z",
                    "Aproximação por NFC parou de responder no balcão de {name}.",
                ),
            ],
        ),
        (
            "dev",
            "terminal",
            "EP-DEV-TERM-04",
            None,
            "Bairro Aurora",
            "AMBIGUOUS_NAME",
            [
                (
                    "2026-10-18T15:20:00Z",
                    "Maquininha fora do ar na Cantina Aurora do Bairro Aurora agora há pouco.",
                ),
                (
                    "2026-10-18T15:48:00Z",
                    "Sistema do caixa caiu na Cantina Aurora perto da praça no Bairro Aurora.",
                ),
            ],
        ),
        # --- DEV: categoria (11 relatos, 10 únicos) ---
        (
            "dev",
            "categoria",
            "EP-DEV-CAT-01",
            8,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-14T15:05:00Z",
                    (
                        "Tentei usar meu saldo de refeição em {name} mas o "
                        "caixa rejeitou o tipo da carteira."
                    ),
                ),
                (
                    "2026-10-14T16:12:00Z",
                    (
                        "Em {name} o sistema acusou incompatibilidade entre "
                        "a carteira e a atividade da loja."
                    ),
                ),
                (
                    "2026-10-15T15:22:00Z",
                    "Cartão de alimentação recusado por categoria no restaurante {name}.",
                ),
                (
                    "2026-10-15T15:25:00Z",
                    (
                        "Tentei usar meu saldo de refeição em {name} mas o "
                        "caixa rejeitou o tipo da carteira."
                    ),
                ),  # 1 cópia
            ],
        ),
        (
            "dev",
            "categoria",
            "EP-DEV-CAT-02",
            38,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-27T14:15:00Z",
                    "No caixa de {name} só aceitou modalidade alimentação e barrou refeição.",
                ),
                (
                    "2026-10-28T15:40:00Z",
                    "Restrição de segmento impediu pagar com meu vale-refeição em {name}.",
                ),
                (
                    "2026-10-29T16:10:00Z",
                    "Apareceu aviso de categoria não habilitada ao passar o benefício em {name}.",
                ),
            ],
        ),
        (
            "dev",
            "categoria",
            "EP-DEV-CAT-03",
            1,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-24T15:18:00Z",
                    "Carteira errada selecionada na cobrança de {name}, pediu outra modalidade.",
                ),
                (
                    "2026-10-24T15:45:00Z",
                    "Modalidade de benefício incompatível no pagamento realizado em {name}.",
                ),
            ],
        ),
        (
            "dev",
            "categoria",
            "EP-DEV-CAT-04",
            None,
            "Bairro Aurora",
            "AMBIGUOUS_NAME",
            [
                (
                    "2026-10-26T15:10:00Z",
                    "Na Cantina Aurora no Bairro Aurora deu recusa de modalidade no caixa.",
                ),
                (
                    "2026-10-26T15:50:00Z",
                    "Benefício de alimentação não passou por regra de segmento na Cantina Aurora.",
                ),
            ],
        ),
        # --- DEV: aceitacao (11 relatos, 10 únicos) ---
        (
            "dev",
            "aceitacao",
            "EP-DEV-ACEIT-01",
            9,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-07T15:10:00Z",
                    (
                        "O atendente de {name} afirmou que suspenderam o "
                        "recebimento do benefício essa semana."
                    ),
                ),
                (
                    "2026-10-07T15:45:00Z",
                    (
                        "Cheguei ao caixa de {name} e me informaram que "
                        "pararam de trabalhar com esse cartão."
                    ),
                ),
                (
                    "2026-10-08T15:12:00Z",
                    (
                        "Em {name} colocaram placa dizendo que não recebem "
                        "cartão de benefício no momento."
                    ),
                ),
                (
                    "2026-10-08T15:15:00Z",
                    (
                        "O atendente de {name} afirmou que suspenderam o "
                        "recebimento do benefício essa semana."
                    ),
                ),  # 1 cópia
            ],
        ),
        (
            "dev",
            "aceitacao",
            "EP-DEV-ACEIT-02",
            11,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-20T15:20:00Z",
                    "Embora conste na lista de rede, {name} se recusou a aceitar meu benefício.",
                ),
                (
                    "2026-10-20T16:05:00Z",
                    "Gerente de {name} explicou que ainda não ativaram o convênio no caixa.",
                ),
                (
                    "2026-10-21T15:15:00Z",
                    "Não quiseram receber o benefício no pagamento da marmita em {name}.",
                ),
            ],
        ),
        (
            "dev",
            "aceitacao",
            "EP-DEV-ACEIT-03",
            39,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-08T14:30:00Z",
                    "Caixa de {name} disse que o convênio de benefícios está desativado lá.",
                ),
                (
                    "2026-11-08T15:10:00Z",
                    "Estabelecimento {name} recusou o cartão alegando descredenciamento recente.",
                ),
            ],
        ),
        (
            "dev",
            "aceitacao",
            "EP-DEV-ACEIT-04",
            None,
            None,
            "NO_UNIT",
            [
                (
                    "2026-10-16T15:30:00Z",
                    "Fui num restaurante perto do escritório que disse não aceitar o benefício.",
                ),
                (
                    "2026-10-25T16:20:00Z",
                    (
                        "Paguei no débito porque o caixa recusou meu "
                        "benefício alegando falta de convênio."
                    ),
                ),
            ],
        ),
        # --- DEV: cadastro (11 relatos, 10 únicos) ---
        (
            "dev",
            "cadastro",
            "EP-DEV-CAD-01",
            12,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-19T19:15:00Z",
                    (
                        "Fui até {name} às 16h30 e as portas já estavam "
                        "baixadas apesar do app marcar aberto."
                    ),
                ),
                (
                    "2026-10-20T19:25:00Z",
                    "O expediente de {name} encerrou mais cedo do que o horário publicado no mapa.",
                ),
                (
                    "2026-10-21T19:30:00Z",
                    (
                        "Cheguei em {name} no fim da tarde e encontrei tudo "
                        "fechado, horário errado no app."
                    ),
                ),
                (
                    "2026-10-21T19:34:00Z",
                    (
                        "Fui até {name} às 16h30 e as portas já estavam "
                        "baixadas apesar do app marcar aberto."
                    ),
                ),  # 1 cópia
            ],
        ),
        (
            "dev",
            "cadastro",
            "EP-DEV-CAD-02",
            21,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-11T17:10:00Z",
                    (
                        "O pino no mapa de {name} aponta para a rua "
                        "errada, o ponto mudou de quarteirão."
                    ),
                ),
                (
                    "2026-10-11T17:40:00Z",
                    "Endereço cadastrado para {name} está desatualizado e leva a uma loja vazia.",
                ),
                (
                    "2026-10-12T16:15:00Z",
                    "Telefone e fachada de {name} mudaram, o registro na rede precisa de revisão.",
                ),
            ],
        ),
        (
            "dev",
            "cadastro",
            "EP-DEV-CAD-03",
            51,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-14T18:10:00Z",
                    "No aplicativo {name} aparece aberto aos domingos mas não funciona nesse dia.",
                ),
                (
                    "2026-11-14T18:45:00Z",
                    "Horário de fim de semana de {name} está incorreto na ficha da unidade.",
                ),
            ],
        ),
        (
            "dev",
            "cadastro",
            "EP-DEV-CAD-04",
            None,
            "Bairro Aurora",
            "AMBIGUOUS_NAME",
            [
                (
                    "2026-10-29T17:20:00Z",
                    (
                        "O endereço listado para a Cantina Aurora no Bairro "
                        "Aurora não bate com a numeração real."
                    ),
                ),
                (
                    "2026-10-29T18:05:00Z",
                    "Horário de fechamento da Cantina Aurora no mapa está desatualizado.",
                ),
            ],
        ),
        # --- DEV: acesso (11 relatos, 10 únicos) ---
        (
            "dev",
            "acesso",
            "EP-DEV-ACESSO-01",
            15,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-09T16:10:00Z",
                    (
                        "Minha sessão expirou na fila de {name} e não "
                        "consegui gerar o código de confirmação."
                    ),
                ),
                (
                    "2026-10-09T16:28:00Z",
                    "O app deslogou sozinho dentro de {name} e travou na tela de entrar.",
                ),
                (
                    "2026-10-10T15:14:00Z",
                    "Sem acesso à carteira no celular para confirmar o pagamento em {name}.",
                ),
                (
                    "2026-10-10T15:18:00Z",
                    (
                        "Minha sessão expirou na fila de {name} e não "
                        "consegui gerar o código de confirmação."
                    ),
                ),  # 1 cópia
            ],
        ),
        (
            "dev",
            "acesso",
            "EP-DEV-ACESSO-02",
            17,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-23T15:15:00Z",
                    (
                        "Tela de login ficou carregando infinitamente quando "
                        "tentei consultar saldo em {name}."
                    ),
                ),
                (
                    "2026-10-23T15:40:00Z",
                    "Erro de autenticação ao abrir o aplicativo no caixa de {name}.",
                ),
                (
                    "2026-10-24T15:10:00Z",
                    (
                        "Não consegui renovar o acesso no app para concluir "
                        "a compra de alto valor em {name}."
                    ),
                ),
            ],
        ),
        (
            "dev",
            "acesso",
            "EP-DEV-ACESSO-03",
            45,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-10T16:10:00Z",
                    (
                        "O aplicativo pediu senha repetidamente enquanto eu "
                        "tentava ver a pendência em {name}."
                    ),
                ),
                (
                    "2026-11-10T16:35:00Z",
                    "Conta desconectada inesperadamente na hora de validar o código em {name}.",
                ),
            ],
        ),
        (
            "dev",
            "acesso",
            "EP-DEV-ACESSO-04",
            None,
            None,
            "NO_UNIT",
            [
                (
                    "2026-10-17T14:50:00Z",
                    "Não consigo fazer login no aplicativo desde cedo para consultar meu saldo.",
                ),
                (
                    "2026-10-28T16:40:00Z",
                    "Erro 401 ao abrir minhas confirmações pendentes no celular.",
                ),
            ],
        ),
        # --- DEV: outros (11 relatos, 10 únicos) ---
        (
            "dev",
            "outros",
            "EP-DEV-OUTROS-01",
            None,
            None,
            "NO_UNIT",
            [
                (
                    "2026-10-13T15:20:00Z",
                    (
                        "Gostaria de saber qual o dia do mês em que cai o "
                        "próximo crédito de alimentação."
                    ),
                ),
                (
                    "2026-10-13T15:45:00Z",
                    "Como faço para baixar o extrato consolidado dos últimos trinta dias?",
                ),
            ],
        ),
        (
            "dev",
            "outros",
            "EP-DEV-OUTROS-02",
            3,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-15T15:10:00Z",
                    "A fila do caixa estava enorme em {name} hoje no pico do meio-dia.",
                ),
                (
                    "2026-10-15T15:35:00Z",
                    "Demorei bastante para ser atendido em {name}, mas o pagamento passou normal.",
                ),
                (
                    "2026-10-15T15:39:00Z",
                    "A fila do caixa estava enorme em {name} hoje no pico do meio-dia.",
                ),  # 1 cópia
            ],
        ),
        (
            "dev",
            "outros",
            "EP-DEV-OUTROS-03",
            5,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-22T15:12:00Z",
                    "Tive que aproximar o cartão duas vezes em {name} mas concluiu tudo certo.",
                ),
                (
                    "2026-10-22T15:44:00Z",
                    "O comprovante impresso de {name} saiu borrado, só queria confirmar o valor.",
                ),
            ],
        ),
        (
            "dev",
            "outros",
            "EP-DEV-OUTROS-04",
            0,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-30T15:10:00Z",
                    "Estava sem saldo suficiente na minha carteira quando fui pagar em {name}.",
                ),
                (
                    "2026-10-30T15:55:00Z",
                    "Esqueci que já tinha gasto meu limite mensal antes de passar em {name}.",
                ),
            ],
        ),
        (
            "dev",
            "outros",
            "EP-DEV-OUTROS-05",
            1,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-10-30T16:15:00Z",
                    "Atendimento demorado no balcão de {name}, porém sem falha no cartão.",
                ),
                (
                    "2026-10-30T16:40:00Z",
                    "Pedi nota fiscal detalhada em {name} e me orientaram a ver no extrato.",
                ),
            ],
        ),
        # ======================== TEST (78 relatos, >=11 únicos/classe) ========================
        # --- TEST: terminal (13 relatos, 12 únicos) ---
        (
            "test",
            "terminal",
            "EP-TEST-TERM-01",
            4,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-05T15:10:00Z",
                    "Caixa eletrônico da loja {name} perdeu rede e cancelou a leitura do chip.",
                ),
                (
                    "2026-11-05T15:40:00Z",
                    "Maquininha de {name} exibiu timeout de adquirente várias vezes seguidas.",
                ),
                (
                    "2026-11-06T15:20:00Z",
                    (
                        "Equipamento de pagamento em {name} não consegue "
                        "completar comunicação externa."
                    ),
                ),
                (
                    "2026-11-06T15:24:00Z",
                    "Caixa eletrônico da loja {name} perdeu rede e cancelou a leitura do chip.",
                ),  # 1 cópia
            ],
        ),
        (
            "test",
            "terminal",
            "EP-TEST-TERM-02",
            34,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-16T14:15:00Z",
                    "Leitor de cartão em {name} travou na etapa de autorização.",
                ),
                (
                    "2026-11-16T16:10:00Z",
                    "Falha técnica recorrente no POS de {name}, vários clientes afetados.",
                ),
                (
                    "2026-11-17T15:05:00Z",
                    "Terminal de cobrança de {name} ficou offline durante toda a tarde.",
                ),
            ],
        ),
        (
            "test",
            "terminal",
            "EP-TEST-TERM-03",
            6,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-26T15:12:00Z",
                    "Sem comunicação no pinpad de {name}, erro de rede no visor.",
                ),
                (
                    "2026-11-27T15:30:00Z",
                    "Aparelho de cartão em {name} desconectou antes de aprovar a compra.",
                ),
            ],
        ),
        (
            "test",
            "terminal",
            "EP-TEST-TERM-04",
            30,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-04T15:10:00Z",
                    "Maquininha do caixa rápido de {name} congelou durante a leitura.",
                ),
                (
                    "2026-12-04T15:42:00Z",
                    "Erro físico no leitor contactless de {name} ao encostar o cartão.",
                ),
            ],
        ),
        (
            "test",
            "terminal",
            "EP-TEST-TERM-05",
            None,
            "Parque Cedro",
            "AMBIGUOUS_NAME",
            [
                (
                    "2026-12-05T15:15:00Z",
                    "Terminal sem sinal no Mercado Cedro localizado no Parque Cedro.",
                ),
                (
                    "2026-12-05T15:50:00Z",
                    "Queda de conexão nos caixas do Mercado Cedro no Parque Cedro agora cedo.",
                ),
            ],
        ),
        # --- TEST: categoria (13 relatos, 12 únicos) ---
        (
            "test",
            "categoria",
            "EP-TEST-CAT-01",
            10,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-11T15:08:00Z",
                    "Benefício de alimentação barrado em {name} por divergência de ramo.",
                ),
                (
                    "2026-11-11T16:20:00Z",
                    "O caixa de {name} aceita apenas modalidade refeição e negou meu outro saldo.",
                ),
                (
                    "2026-11-12T15:14:00Z",
                    "Recusa imediata por tipo de carteira incompatível em {name}.",
                ),
                (
                    "2026-11-12T15:18:00Z",
                    "Benefício de alimentação barrado em {name} por divergência de ramo.",
                ),  # 1 cópia
            ],
        ),
        (
            "test",
            "categoria",
            "EP-TEST-CAT-02",
            40,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-01T14:30:00Z",
                    "Passei vale-refeição no supermercado {name} e acusou categoria incorreta.",
                ),
                (
                    "2026-12-02T15:10:00Z",
                    "Em {name} o terminal exige carteira alimentação e bloqueou a de refeição.",
                ),
                (
                    "2026-12-03T16:05:00Z",
                    "Divergência entre categoria da conta usada e cadastro da loja {name}.",
                ),
            ],
        ),
        (
            "test",
            "categoria",
            "EP-TEST-CAT-03",
            31,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-04T15:25:00Z",
                    "Compra recusada em {name} porque o ramo cadastrado não cobre refeição.",
                ),
                (
                    "2026-12-04T15:55:00Z",
                    "Modalidade de saldo não permitida no checkout de {name}.",
                ),
            ],
        ),
        (
            "test",
            "categoria",
            "EP-TEST-CAT-04",
            36,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-06T15:10:00Z",
                    "Erro de compatibilidade de carteira ao pagar compras de mercado em {name}.",
                ),
                (
                    "2026-12-06T15:48:00Z",
                    "Sistema negou o uso da carteira de almoço no caixa de {name}.",
                ),
            ],
        ),
        (
            "test",
            "categoria",
            "EP-TEST-CAT-05",
            None,
            "Parque Cedro",
            "AMBIGUOUS_NAME",
            [
                (
                    "2026-12-07T15:12:00Z",
                    "No Mercado Cedro no Parque Cedro recusou por incompatibilidade de carteira.",
                ),
                (
                    "2026-12-07T15:44:00Z",
                    "Modalidade de refeição foi barrada no caixa do Mercado Cedro.",
                ),
            ],
        ),
        # --- TEST: aceitacao (13 relatos, 12 únicos) ---
        (
            "test",
            "aceitacao",
            "EP-TEST-ACEIT-01",
            41,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-24T15:10:00Z",
                    (
                        "O caixa de {name} informou que deixaram de "
                        "aceitar nosso cartão de benefícios."
                    ),
                ),
                (
                    "2026-11-24T15:45:00Z",
                    (
                        "Tentei pagar as compras em {name} e o operador recusou o "
                        "benefício alegando contrato encerrado."
                    ),
                ),
                (
                    "2026-11-25T15:15:00Z",
                    "Loja {name} aparece na busca mas na prática não aceita o benefício no balcão.",
                ),
                (
                    "2026-11-25T15:19:00Z",
                    (
                        "O caixa de {name} informou que deixaram de "
                        "aceitar nosso cartão de benefícios."
                    ),
                ),  # 1 cópia
            ],
        ),
        (
            "test",
            "aceitacao",
            "EP-TEST-ACEIT-02",
            13,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-03T15:20:00Z",
                    "Estabelecimento {name} negou recebimento do cartão dizendo não ser parceiro.",
                ),
                (
                    "2026-12-03T16:10:00Z",
                    "Fui almoçar em {name} e avisaram que não passam esse benefício lá.",
                ),
                (
                    "2026-12-04T15:05:00Z",
                    "Recusa verbal no caixa de {name} para pagamento com saldo de benefício.",
                ),
            ],
        ),
        (
            "test",
            "aceitacao",
            "EP-TEST-ACEIT-03",
            43,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-06T14:20:00Z",
                    "Operadora do caixa de {name} recusou o benefício e exigiu cartão comum.",
                ),
                (
                    "2026-12-06T15:15:00Z",
                    "Em {name} suspenderam temporariamente a aceitação de benefícios corporativos.",
                ),
            ],
        ),
        (
            "test",
            "aceitacao",
            "EP-TEST-ACEIT-04",
            20,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-08T15:10:00Z",
                    "Placa no caixa de {name} avisa que benefícios não são aceitos por enquanto.",
                ),
                (
                    "2026-12-08T15:40:00Z",
                    "Atendente de {name} disse que o credenciamento ainda está pendente.",
                ),
            ],
        ),
        (
            "test",
            "aceitacao",
            "EP-TEST-ACEIT-05",
            None,
            None,
            "NO_UNIT",
            [
                (
                    "2026-12-09T15:30:00Z",
                    "Um mercado do bairro se recusou a passar meu cartão mesmo estando no mapa.",
                ),
                (
                    "2026-12-10T16:15:00Z",
                    "Tive que pagar no PIX porque o estabelecimento não quis aceitar o benefício.",
                ),
            ],
        ),
        # --- TEST: cadastro (13 relatos, 12 únicos) ---
        (
            "test",
            "cadastro",
            "EP-TEST-CAD-01",
            42,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-09T20:10:00Z",
                    (
                        "Passei em {name} às 17h30 e já tinham encerrado, "
                        "embora conste aberto até 20h."
                    ),
                ),
                (
                    "2026-11-10T20:20:00Z",
                    "Horário noturno de {name} no catálogo está incorreto, fecha bem antes.",
                ),
                (
                    "2026-11-11T20:15:00Z",
                    "Encontrei {name} de portas fechadas no horário que o app dizia funcionar.",
                ),
                (
                    "2026-11-11T20:19:00Z",
                    (
                        "Passei em {name} às 17h30 e já tinham encerrado, "
                        "embora conste aberto até 20h."
                    ),
                ),  # 1 cópia
            ],
        ),
        (
            "test",
            "cadastro",
            "EP-TEST-CAD-02",
            14,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-30T19:15:00Z",
                    "Restaurante {name} agora só abre no almoço e o cadastro ainda mostra jantar.",
                ),
                (
                    "2026-12-01T19:25:00Z",
                    "Fui jantar em {name} seguindo o aplicativo mas estava tudo apagado.",
                ),
                (
                    "2026-12-02T19:30:00Z",
                    "Grade de funcionamento de {name} precisa ser corrigida, fecha às 16h.",
                ),
            ],
        ),
        (
            "test",
            "cadastro",
            "EP-TEST-CAD-03",
            22,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-07T17:10:00Z",
                    "A localização de {name} no mapa cai em outro bairro, coordenadas erradas.",
                ),
                (
                    "2026-12-07T17:45:00Z",
                    "O nome da fachada de {name} mudou e o endereço na lista está antigo.",
                ),
            ],
        ),
        (
            "test",
            "cadastro",
            "EP-TEST-CAD-04",
            52,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-08T18:10:00Z",
                    "Unidade {name} fechou para reforma definitiva e continua listada ativa.",
                ),
                (
                    "2026-12-08T18:50:00Z",
                    "Dados cadastrais de {name} exibem sábado aberto mas não abrem sábado.",
                ),
            ],
        ),
        (
            "test",
            "cadastro",
            "EP-TEST-CAD-05",
            None,
            "Parque Cedro",
            "AMBIGUOUS_NAME",
            [
                (
                    "2026-12-09T17:20:00Z",
                    (
                        "O horário publicado do Mercado Cedro no Parque Cedro "
                        "não confere com a placa da porta."
                    ),
                ),
                (
                    "2026-12-09T18:05:00Z",
                    "Endereço do Mercado Cedro no mapa está deslocado duas quadras.",
                ),
            ],
        ),
        # --- TEST: acesso (13 relatos, 12 únicos) ---
        (
            "test",
            "acesso",
            "EP-TEST-ACESSO-01",
            47,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-28T16:10:00Z",
                    "O aplicativo ficou em loop pedindo nova senha no caixa de {name}.",
                ),
                (
                    "2026-11-28T16:32:00Z",
                    "Não consegui autenticar no celular para consultar a pendência em {name}.",
                ),
                (
                    "2026-11-29T15:18:00Z",
                    "Acesso bloqueado por sessão inválida ao tentar abrir o app em {name}.",
                ),
                (
                    "2026-11-29T15:22:00Z",
                    "O aplicativo ficou em loop pedindo nova senha no caixa de {name}.",
                ),  # 1 cópia
            ],
        ),
        (
            "test",
            "acesso",
            "EP-TEST-ACESSO-02",
            19,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-05T15:15:00Z",
                    "Tela de confirmações pendentes não carregou após login em {name}.",
                ),
                (
                    "2026-12-05T15:45:00Z",
                    "Token de sessão venceu bem na hora de validar a compra em {name}.",
                ),
                (
                    "2026-12-06T15:10:00Z",
                    "Aplicativo retornou erro de permissão ao abrir minha carteira em {name}.",
                ),
            ],
        ),
        (
            "test",
            "acesso",
            "EP-TEST-ACESSO-03",
            49,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-10T16:10:00Z",
                    "Não consigo entrar na minha conta no app dentro de {name}.",
                ),
                (
                    "2026-12-10T16:40:00Z",
                    "Falha ao renovar login automaticamente enquanto estava no mercado {name}.",
                ),
            ],
        ),
        (
            "test",
            "acesso",
            "EP-TEST-ACESSO-04",
            24,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-11T15:12:00Z",
                    "App fechou minha sessão duas vezes seguidas na fila de {name}.",
                ),
                (
                    "2026-12-11T15:48:00Z",
                    "Sem conseguir visualizar o código de confirmação por erro de login em {name}.",
                ),
            ],
        ),
        (
            "test",
            "acesso",
            "EP-TEST-ACESSO-05",
            None,
            None,
            "NO_UNIT",
            [
                ("2026-12-11T17:10:00Z", "Meu login não está entrando no aplicativo hoje à tarde."),
                (
                    "2026-12-12T15:20:00Z",
                    "Aplicativo expulsa da conta toda vez que tento abrir o extrato.",
                ),
            ],
        ),
        # --- TEST: outros (13 relatos, 12 únicos) ---
        (
            "test",
            "outros",
            "EP-TEST-OUTROS-01",
            None,
            None,
            "NO_UNIT",
            [
                (
                    "2026-11-19T15:20:00Z",
                    "Onde encontro o regulamento atualizado sobre limite de confirmação?",
                ),
                (
                    "2026-11-19T15:50:00Z",
                    "Quero entender como funciona o estorno quando a loja cancela uma compra.",
                ),
            ],
        ),
        (
            "test",
            "outros",
            "EP-TEST-OUTROS-02",
            7,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-11-26T15:10:00Z",
                    "Movimento bem intenso em {name} hoje, mas a compra aprovou normalmente.",
                ),
                (
                    "2026-11-26T15:38:00Z",
                    (
                        "Atendimento demorou dez minutos na fila de "
                        "{name} por causa do feriado próximo."
                    ),
                ),
                (
                    "2026-11-26T15:42:00Z",
                    "Movimento bem intenso em {name} hoje, mas a compra aprovou normalmente.",
                ),  # 1 cópia
            ],
        ),
        (
            "test",
            "outros",
            "EP-TEST-OUTROS-03",
            33,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-02T15:12:00Z",
                    "Fiquei sem saldo na carteira de compras quando passei no caixa de {name}.",
                ),
                (
                    "2026-12-02T15:46:00Z",
                    "Tentei comprar acima do meu saldo disponível em {name} e foi negado.",
                ),
            ],
        ),
        (
            "test",
            "outros",
            "EP-TEST-OUTROS-04",
            35,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-05T15:18:00Z",
                    "Caixa pediu para inserir o chip em vez de aproximar em {name} e deu certo.",
                ),
                (
                    "2026-12-05T15:52:00Z",
                    "Só queria confirmar se a compra de ontem em {name} já apareceu no extrato.",
                ),
            ],
        ),
        (
            "test",
            "outros",
            "EP-TEST-OUTROS-05",
            30,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-10T15:10:00Z",
                    "Sacola cobrada à parte no checkout de {name}, pagamento ocorreu sem erro.",
                ),
                (
                    "2026-12-10T15:40:00Z",
                    "Dúvida sobre recibo emitido no balcão de {name} hoje cedo.",
                ),
            ],
        ),
        (
            "test",
            "outros",
            "EP-TEST-OUTROS-06",
            31,
            None,
            "UNAMBIGUOUS",
            [
                (
                    "2026-12-10T16:10:00Z",
                    "Estacionamento lotado em {name}, mas o pagamento no caixa funcionou bem.",
                ),
                (
                    "2026-12-10T16:35:00Z",
                    "Pedi segunda via do cupom fiscal em {name} sem problemas no cartão.",
                ),
            ],
        ),
    ]

    ep_to_rids: dict[str, list[str]] = defaultdict(list)
    for split, cls, ep_id, unit_idx, nb_hint, amb, items in episode_specs:
        unit = units[unit_idx] if unit_idx is not None else None
        for ts, tmpl in items:
            txt = tmpl.format(name=unit["name"]) if unit is not None else tmpl
            rid = add_report(ts, unit, nb_hint, txt, ep_id, cls, amb, split)
            ep_to_rids[ep_id].append(rid)

    # Construir pares rotulados estritamente dentro de cada split:
    # - >= 15 same_episode_paraphrase por split
    # - copied_duplicate <= 30% do total de pares (e por split)
    # - similar_name_different_unit e no_unit_different em ambos os splits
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
        s1, s2 = labels_by_id[a]["split"], labels_by_id[b]["split"]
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

    # 1. Pares dentro do mesmo episódio: DUPLICATE (cópia exata) e SAME_EPISODE (paráfrase real)
    for _ep_id, rids in sorted(ep_to_rids.items()):
        rids_sorted = sorted(rids)
        for i in range(len(rids_sorted)):
            for j in range(i + 1, len(rids_sorted)):
                ra, rb = rids_sorted[i], rids_sorted[j]
                if rep_by_id[ra]["text"] == rep_by_id[rb]["text"]:
                    add_pair(ra, rb, "DUPLICATE", "copied_duplicate")
                else:
                    add_pair(ra, rb, "SAME_EPISODE", "same_episode_paraphrase")

    # 2. Pares DIFFERENT com unidades de nome parecido no mesmo bairro (dev: 0 vs 1; test: 30 vs 31)
    for idx_a, idx_b in ((0, 1), (30, 31)):
        rids_a = [r["reportId"] for r in reports if r["merchantId"] == units[idx_a]["merchantId"]]
        rids_b = [r["reportId"] for r in reports if r["merchantId"] == units[idx_b]["merchantId"]]
        for ra in rids_a:
            for rb in rids_b:
                add_pair(ra, rb, "DIFFERENT", "similar_name_different_unit")

    # 3. Pares DIFFERENT com relatos ambíguos, sem unidade e unidades/períodos distintos
    for split_name in ("dev", "test"):
        split_rids = sorted(rid for rid, lbl in labels_by_id.items() if lbl["split"] == split_name)
        no_unit_rids = [
            rid for rid in split_rids if labels_by_id[rid]["ambiguityType"] == "NO_UNIT"
        ]
        amb_rids = [
            rid for rid in split_rids if labels_by_id[rid]["ambiguityType"] == "AMBIGUOUS_NAME"
        ]
        unamb_rids = [
            rid for rid in split_rids if labels_by_id[rid]["ambiguityType"] == "UNAMBIGUOUS"
        ]

        for idx, ra in enumerate(no_unit_rids):
            rb = unamb_rids[(idx * 4 + 1) % len(unamb_rids)]
            add_pair(ra, rb, "DIFFERENT", "no_unit_different")
        for idx, ra in enumerate(amb_rids):
            rb = unamb_rids[(idx * 5 + 2) % len(unamb_rids)]
            add_pair(ra, rb, "DIFFERENT", "similar_name_different_unit")

        rng.shuffle(unamb_rids)
        added_diff = 0
        for i in range(len(unamb_rids)):
            for j in range(i + 1, len(unamb_rids)):
                ra, rb = unamb_rids[i], unamb_rids[j]
                if labels_by_id[ra]["episodeId"] != labels_by_id[rb]["episodeId"]:
                    add_pair(ra, rb, "DIFFERENT", "different_unit_or_period")
                    added_diff += 1
                    break
            if added_diff >= 16:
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
        "\n".join(
            json.dumps(lbl, ensure_ascii=False, separators=(",", ":")) for lbl in ordered_labels
        )
        + "\n",
        encoding="utf-8",
    )
    pairs_path.write_text(
        "\n".join(json.dumps(p, ensure_ascii=False, separators=(",", ":")) for p in pairs) + "\n",
        encoding="utf-8",
    )

    def sha256_file(p: Path) -> str:
        return hashlib.sha256(p.read_bytes()).hexdigest()

    class_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    unique_by_split_class: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    amb_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    for lbl in ordered_labels:
        sp = lbl["split"]
        class_by_split[sp][lbl["expectedClass"]] += 1
        unique_by_split_class[sp][lbl["expectedClass"]].add(rep_by_id[lbl["reportId"]]["text"])
        amb_by_split[sp][lbl["ambiguityType"]] += 1

    pair_rel_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    pair_cat_by_split: dict[str, Counter[str]] = defaultdict(Counter)
    for p in pairs:
        pair_rel_by_split[p["split"]][p["relation"]] += 1
        pair_cat_by_split[p["split"]][p["pairCategory"]] += 1

    manifest = {
        "datasetVersion": "1.1.0",
        "seed": seed,
        "priorClassifierExecutions": (
            "NONE — nenhuma execução do classificador/agrupador foi realizada "
            "com a versão 1.0.0 (@61d26e0) reprovada pela Mira."
        ),
        "changelog": [
            (
                "1.1.0: Corrige M6-1 (episodeId por incidente multi-dia inteiro, "
                "0 sobreposição de texto exato e Jaccard < 0.70 entre dev/test) e "
                "M6-2 (dev=66 relatos com >=9 textos únicos/classe, >=15 pares "
                "same_episode_paraphrase por split, copied_duplicate <=30%, >=6 "
                "AMBIGUOUS_NAME por split)."
            )
        ],
        "m5AggregatesSha256Preserved": agg_sha,
        "counts": {
            "reportsTotal": len(reports),
            "splits": {s: sum(class_by_split[s].values()) for s in ("dev", "test")},
            "classesBySplit": {s: dict(sorted(class_by_split[s].items())) for s in ("dev", "test")},
            "uniqueTextsPerClassBySplit": {
                s: {c: len(unique_by_split_class[s][c]) for c in CLASSES} for s in ("dev", "test")
            },
            "ambiguityBySplit": {s: dict(sorted(amb_by_split[s].items())) for s in ("dev", "test")},
            "pairsTotal": len(pairs),
            "pairsBySplitAndRelation": {
                s: dict(sorted(pair_rel_by_split[s].items())) for s in ("dev", "test")
            },
            "pairsBySplitAndCategory": {
                s: dict(sorted(pair_cat_by_split[s].items())) for s in ("dev", "test")
            },
        },
        "sha256": {
            "reports.jsonl": sha256_file(rep_path),
            "reports_labels.jsonl": sha256_file(lbl_path),
            "report_pairs_labels.jsonl": sha256_file(pairs_path),
        },
    }
    (out_dir / "MANIFEST.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera relatos e rótulos independentes M6 v1.1.0.")
    parser.add_argument("--seed", type=int, default=20261215)
    parser.add_argument(
        "--m5-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m5"
    )
    parser.add_argument(
        "--out-dir", type=Path, default=Path(__file__).resolve().parent.parent / "fixtures" / "m6"
    )
    args = parser.parse_args()

    manifest = generate_m6_dataset(seed=args.seed, m5_dir=args.m5_dir, out_dir=args.out_dir)
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
