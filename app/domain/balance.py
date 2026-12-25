"""Por que o saldo mudou: contas só com o livro do Java, texto só de frases fixas, sem modelo."""

import re
import unicodedata
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import Enum
from functools import partial

from app.domain.input import LOCAL, guard_model_input
from app.domain.limits import JavaFailure, ReadBudget, UserLimiter
from app.domain.models import (
    Action,
    DiagnosisRequest,
    DiagnosisResponse,
    Movement,
    Outcome,
    StatementEvidence,
    WalletStatement,
)
from app.domain.rules import reais
from app.integrations.java import JavaClient, LedgerEntry, WalletBalance
from app.operations.shops import shop_name

WINDOW_DAYS = 7
PAGE_SIZE = 100
MAX_PAGES = 2
# Duas passagens de extrato, saldo e nova leitura do total, mais a repetição de uma falha
# transitória. As demais perguntas seguem com 3.
MAX_READS = 2 * (MAX_PAGES + 2) + 1


class BalanceQuestion(Enum):
    OWN = "OWN"
    OTHERS = "OTHERS"


_CHANGE = (
    r"(?:mud(?:ou|aram)|alter(?:ou|aram)|diminuiu|diminuiram|baix(?:ou|aram)|caiu|cairam|"
    r"reduziu|aument(?:ou|aram)|subiu|subiram|desceu|sumiu|zerou|"
    r"(?:esta|ta|ficou)\s+(?:menor|maior|diferente|zerado|mais\s+(?:baixo|alto)))"
)
_OF = r"(?:(?:o|os|no|nos|do|dos|de|com|meu|meus)\s+){0,3}"
# "Não mudou" não é mudança: "não" entre "saldo" e o verbo, ou logo antes do verbo, descarta.
_BALANCE_CHANGE = re.compile(
    rf"\bsaldos?(?:\s+(?!(?:e|mas|que|porque|se|nao|nem|compras?)\b)[^\W\d_]+){{0,5}}\s+{_CHANGE}\b"
    rf"|(?<!\bnao )(?<!\bnem )\b{_CHANGE}\s+{_OF}saldos?\b"
    rf"|\b(?:mudanca|queda|diferenca|variacao|reducao|aconteceu|houve|mexeu|mexeram)\s+{_OF}saldos?\b"
)
# Recusa, falha, pendência, regra, previsão, conselho e gasto por categoria seguem o caminho
# que já tinham.
_OTHER_TOPIC = re.compile(
    r"\b(?:recus\w*|negad[ao]s?|negou|reprov\w*|insuficiente|falh(?:ou|aram)|"
    r"(?:deu|deram|dando|com)\s+(?:um\s+|uma\s+)?(?:erro|falha)|"
    r"nao\s+(?:foi\s+|foram\s+)?(?:pass|aprov|autoriz|conclu|finaliz|aceit)\w*|"
    r"pendentes?|pendencias?|regras?|regulamento|politica|vai|vao|vou|devo|deveria|"
    r"como\s+(?:faco|posso|aumento)|quanto\s+(?:\w+\s+){0,3}(?:gast\w+))\b"
)
_THIRD_PARTY = re.compile(
    r"colegas?|equipe|funcionari[ao]s?|colaborador(?:a|es|as)?|marido|espos[ao]|"
    r"filh[ao]s?|mae|pai|pais|irmaos?|irmas?|amig[ao]s?|chefe|namorad[ao]|vizinh[ao]|"
    r"clientes?|usuari[ao]s?|outr[ao]s?|del[ea]s?"
)
# De quem é o saldo: só o trecho logo depois de "saldo", até o verbo ou outra oração.
_OWNER_PART = re.compile(
    rf"\bsaldos?((?:\s+(?!{_CHANGE}\b|(?:e|mas|que|porque|se|depois|quando|desde|apos|por)\b)"
    r"[^\W\d_]+){1,8})",
    re.IGNORECASE,
)
_OWNER = re.compile(
    r"\b(?:d[aeo]s?\s+(?P<mine>(?:meus?|minhas?)\s+)?(?P<word>[^\W\d_]+)|(?P<pronoun>del[ea]s?))\b",
    re.IGNORECASE,
)
_NOT_A_PERSON = frozenset(
    "conta contas carteira carteiras cartao cartoes vale vales ticket tickets auxilio beneficio "
    "beneficios refeicao alimentacao vr va app aplicativo restaurante mercado almoco jantar "
    "lanche estorno credito debito compra loja empresa rh hoje ontem semana mes dia nada".split()
)


def balance_question(question: str) -> BalanceQuestion | None:
    """Regra local. Na dúvida devolve None e a pergunta segue o caminho das tentativas.

    A resposta é sempre do titular do token, então errar a pessoa não expõe dado alheio.
    """
    plain = unicodedata.normalize("NFKD", question)
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch))
    text = plain.lower()
    if not _BALANCE_CHANGE.search(text) or _OTHER_TOPIC.search(text):
        return None
    unknown = False
    for part in _OWNER_PART.finditer(plain):
        for owner in _OWNER.finditer(part[1]):
            word = owner["word"] or owner["pronoun"]
            if _THIRD_PARTY.fullmatch(word.lower()):
                return BalanceQuestion.OTHERS
            if owner["mine"] or word.lower() in _NOT_A_PERSON:
                continue
            # "do João" é nome. "do joão" ou uma palavra fora da lista fica sem resposta de saldo.
            if word.istitle():
                return BalanceQuestion.OTHERS
            unknown = True
    return None if unknown else BalanceQuestion.OWN


@dataclass(frozen=True)
class Snapshot:
    wallets: tuple[WalletBalance, ...]
    entries: tuple[LedgerEntry, ...]
    complete: bool

    def opening(self, wallet: WalletBalance, since: datetime) -> int:
        return wallet.cents - sum(
            e.signed for e in self.entries if e.wallet_id == wallet.wallet_id and e.at >= since
        )


async def _snapshot(
    since: datetime, token: str, java: JavaClient, budget: ReadBudget, check: Callable[[str], None]
) -> Snapshot | None:
    """Extrato, saldo e de novo o total do extrato. None quando as leituras não fecham.

    O livro só recebe inclusões. Com o mesmo total antes e depois, nada entrou no meio, e o
    saldo lido é o desse extrato. Só saldo e extrato não bastariam: a diferença não apareceria.
    """
    entries: list[LedgerEntry] = []
    total = None
    complete = False
    for number in range(MAX_PAGES):
        read = await budget.read(
            partial(java.get_my_statement, token=token, page=number, size=PAGE_SIZE)
        )
        check(read.subject)
        if total is not None and read.value.total != total:
            return None
        total = read.value.total
        entries.extend(read.value.entries)
        whole = len(entries) >= total
        complete = whole or (bool(entries) and entries[-1].at < since)
        if complete or not read.value.entries:
            break
    balances = await budget.read(lambda: java.get_my_balances(token=token))
    check(balances.subject)
    last = await budget.read(lambda: java.get_my_statement(token=token, page=0, size=1))
    check(last.subject)
    if last.value.total != total:
        return None
    if not {e.wallet_id for e in entries} <= {w.wallet_id for w in balances.value}:
        raise JavaFailure(500)
    result = Snapshot(balances.value, tuple(entries), complete)
    if complete:
        for wallet in result.wallets:
            older = sum(e.signed for e in entries if e.wallet_id == wallet.wallet_id)
            if result.opening(wallet, since) < 0 or (whole and older != wallet.cents):
                return None
    return result


def _plural(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


def _day(instant: datetime) -> str:
    return instant.astimezone(LOCAL).strftime("%d/%m")


def _movement(entry: LedgerEntry, purchase: LedgerEntry | None) -> Movement:
    shop = entry.shop or (purchase.shop if purchase else None)
    return Movement(
        entry_id=entry.id,
        kind=entry.kind,
        amount_cents=entry.cents,
        occurred_at=entry.at,
        demo_shop_name=shop_name(shop) if shop else None,
        reversed_entry_id=entry.reversed_id,
        reversed_occurred_at=purchase.at if purchase else None,
    )


def _reversal_lines(reversals: list[Movement]) -> list[str]:
    """Estornos iguais viram uma linha só: repetidos, pareceriam lançamento em dobro."""
    groups = Counter(
        (
            m.amount_cents,
            _day(m.occurred_at),
            _day(m.reversed_occurred_at) if m.reversed_occurred_at else None,
            m.demo_shop_name,
        )
        for m in reversals
    )
    lines = []
    for (cents, day, bought, name), count in list(groups.items())[:3]:
        shop = f" em {name} (nome fictício da demo)" if name else ""
        if count == 1:
            origin = f"a compra de {bought}" if bought else "uma compra que não localizei"
            start = f"O estorno de {reais(cents)} em {day} devolveu"
        else:
            origin = f"compras de {bought}" if bought else "compras que não localizei"
            start = f"{count} estornos de {reais(cents)} em {day} devolveram"
        where = "" if bought else " no trecho consultado"
        lines.append(f"{start} {origin}{where}{shop}.")
    rest = sum(list(groups.values())[3:])
    if rest:
        lines.append(f"Há mais {_plural(rest, 'estorno', 'estornos')} no período.")
    return lines


def _wallet_lines(wallet: WalletStatement, category: str) -> list[str]:
    def group(kind: str) -> list[Movement]:
        return [m for m in wallet.movements if m.kind == kind]

    def part(items: list[Movement], one: str, many: str) -> str:
        return f"{reais(sum(m.amount_cents for m in items))} em {_plural(len(items), one, many)}"

    now = reais(wallet.current_cents)
    if wallet.opening_cents is None:
        return [f"{category}: saldo atual de {now}."]
    if not wallet.movements:
        return [f"{category}: {now}, sem movimentos no período."]
    credits, purchases, reversals = map(group, ("CREDIT", "PURCHASE", "REVERSAL"))
    parts = []
    if credits:
        parts.append("+ " + part(credits, "crédito", "créditos"))
    if purchases:
        parts.append("− " + part(purchases, "compra", "compras"))
    if reversals:
        parts.append("+ " + part(reversals, "estorno", "estornos"))
    lines = [
        f"{category}: de {reais(wallet.opening_cents)} para {now}.",
        " · ".join(parts) + ".",
    ]
    lines += _reversal_lines(reversals)
    return lines


async def explain_balance(
    body: DiagnosisRequest,
    token: str,
    java: JavaClient,
    budget: ReadBudget,
    limiter: UserLimiter,
    request_id: str,
    now: datetime,
    on_authorized: Callable[[], None] | None = None,
) -> DiagnosisResponse:
    budget.limit = MAX_READS
    first_day = now.astimezone(LOCAL).date() - timedelta(days=WINDOW_DAYS)
    since = datetime.combine(first_day, time.min, LOCAL)
    owner: str | None = None

    def check(subject: str) -> None:
        # A primeira leitura autoriza o token. Limite e barreira vêm depois, como nas tentativas.
        nonlocal owner
        if owner is None:
            owner = subject
            if not limiter.allow(subject):
                raise JavaFailure(429, limiter.retry_after(subject))
            guard_model_input(body.question)
            if on_authorized:
                on_authorized()
        elif subject != owner:
            raise JavaFailure(500)

    snapshot = await _snapshot(since, token, java, budget, check)
    if snapshot is None:
        snapshot = await _snapshot(since, token, java, budget, check)

    def unanswered(message: str) -> DiagnosisResponse:
        return DiagnosisResponse(
            request_id=request_id,
            outcome=Outcome.INSUFFICIENT_EVIDENCE,
            next_action=Action.NONE,
            message=message,
        )

    if snapshot is None:
        return unanswered(
            "Não foi possível conferir o saldo com o extrato agora. "
            "Tente de novo em instantes ou consulte Minha carteira."
        )
    if not snapshot.wallets:
        return unanswered("Não encontrei carteira nesta conta.")

    by_id = {e.id: e for e in snapshot.entries if e.kind == "PURCHASE"}

    def purchase(entry: LedgerEntry) -> LedgerEntry | None:
        found = by_id.get(entry.reversed_id) if entry.reversed_id is not None else None
        return found if found and found.wallet_id == entry.wallet_id else None

    wallets = []
    lines = [f"Suas carteiras desde o início de {first_day:%d/%m}:"]
    for item in snapshot.wallets:
        wallet = WalletStatement(
            wallet_category=item.category,
            opening_cents=snapshot.opening(item, since) if snapshot.complete else None,
            current_cents=item.cents,
            movements=[
                _movement(e, purchase(e))
                for e in snapshot.entries
                if e.wallet_id == item.wallet_id and e.at >= since
            ],
        )
        wallets.append(wallet)
        lines += _wallet_lines(wallet, (item.category or "outra carteira").capitalize())
    if not snapshot.complete:
        lines.append(
            "Há movimentos demais no período para uma consulta. A lista está incompleta, "
            "então não calculo o saldo inicial. Consulte o extrato em Minha carteira."
        )
    lines.append("Recusas e compras pendentes não mudam o saldo.")
    return DiagnosisResponse(
        request_id=request_id,
        outcome=Outcome.EXPLAINED if snapshot.complete else Outcome.INSUFFICIENT_EVIDENCE,
        next_action=Action.VIEW_WALLET,
        as_of=now,
        message="\n".join(lines),
        evidence=[
            StatementEvidence(
                id="wallet-statement", since=since, complete=snapshot.complete, wallets=wallets
            )
        ],
    )
