"""A pergunta é sobre mudança de saldo? De quem? Regra local, sem modelo.

Procura três coisas na mesma oração: o objeto (saldo, dinheiro, carteira), o que houve com ele
(mudou, está menor, não bate, para onde foi) e de quem é. Compra, recusa, regra e previsão vetam.
"""

import re
import unicodedata
from enum import Enum


class BalanceQuestion(Enum):
    OWN = "OWN"
    OTHERS = "OTHERS"
    # Quanto tenho, onde vejo, "não mudou": é da tela de carteira, não do assistente.
    LOOKUP = "LOOKUP"


_SHORT = {
    "pq": "por que",
    "oq": "o que",
    "q": "que",
    "kd": "cade",
    "to": "estou",
    "tou": "estou",
    "ta": "esta",
    "tao": "tao",
    "tava": "estava",
    "pra": "para",
    "pro": "para o",
    "sldo": "saldo",
    "mudo": "mudou",
    "din": "dinheiro",
}
# Alvos da correção de digitação e palavras reais parecidas que não podem ser trocadas.
_TYPO_TARGETS = (
    "saldo dinheiro diminuiu aumentou diferente carteira cartao mudou beneficio credito "
    "alimentacao refeicao sumiu"
).split()
_REAL_WORDS = frozenset(
    "saldos salto saltos soldo saldou aumento aumentos aumenta cartaz cartas carteiras carteiro "
    "beneficios creditos credite credita creditou diferentes sumir mudos mudei mudam".split()
)


def _one_typo(word: str, target: str) -> bool:
    """Uma letra trocada, a mais, a menos ou duas vizinhas invertidas."""
    if abs(len(word) - len(target)) > 1:
        return False
    start = 0
    while start < min(len(word), len(target)) and word[start] == target[start]:
        start += 1
    left, right = word[start:], target[start:]
    return (
        left[1:] == right[1:]
        or left[1:] == right
        or left == right[1:]
        or (left[:2] == right[:2][::-1] and left[2:] == right[2:])
    )


def _word(word: str) -> str:
    if word in _SHORT:
        return _SHORT[word]
    if len(word) < 5 or word in _REAL_WORDS or word in _TYPO_TARGETS:
        return word
    return next((target for target in _TYPO_TARGETS if _one_typo(word, target)), word)


def _normalize(question: str) -> str:
    plain = unicodedata.normalize("NFKD", question)
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch)).lower()
    plain = re.sub(r"(?<=\w)-(?=\w)", " ", plain)
    return re.sub(r"[^\W\d_]+", lambda match: _word(match.group(0)), plain)


# Mudança já ocorrida ou em curso.
_ROOT_OU = r"(?:mud|alter|baix|aument|zer|evapor|abaix|despenc|oscil|vari|vir|cheg|cort)"
_ROOT_IU = r"(?:diminu|reduz|sub|sum|ca)"
_ROOT_EU = r"(?:encolh|desc|cresc|desaparec|emagrec|derret)"
_PAST = (
    rf"(?:{_ROOT_OU}(?:ou|aram)|{_ROOT_IU}(?:iu|iram)|{_ROOT_EU}(?:eu|eram)|perdi|perdeu|perderam)"
)
_GOING = rf"(?:{_ROOT_OU}(?:ando|ad[ao]s?)|{_ROOT_IU}(?:indo|id[ao]s?)|{_ROOT_EU}(?:endo|id[ao]s?))"
_INFINITIVE = rf"(?:{_ROOT_OU}ar|{_ROOT_IU}ir|{_ROOT_EU}er)"
_NOUN = (
    r"(?:mudancas?|quedas?|diferencas?|variac(?:ao|oes)|reduc(?:ao|oes)|alterac(?:ao|oes)"
    r"|oscilac(?:ao|oes)|movimentac(?:ao|oes)|movimentos?|aumentos?|diminuic(?:ao|oes)|origem"
    r"|lancamentos?)"
)
_ODD = (
    r"(?:diferentes?|menor(?:es)?|maior(?:es)?|zerad[ao]s?|errad[ao]s?|estranh[ao]s?"
    r"|esquisit[ao]s?|negativ[ao]s?|abaixo|acima)"
)
_MORE_OR_LESS = (
    r"(?:(?:tenho|tinha|tem|havia|esta|estou|estava|ficou|fiquei|sobrou|restou|veio|era|com|a"
    r"|apareceu)\s+(?:(?:com|bem|muito|um|uns|pouco|tao|so|valor)\s+){0,3}(?:mais|menos)\b)"
)
_PUZZLE = (
    r"(?:nao\s+(?:reconheco|entendi|entendo|(?:esta\s+)?bat\w+|(?:esta\s+)?fech\w+|confere"
    r"|corresponde|conheco|(?:e|esta)\s+(?:mais|cert[ao]|o\s+que)|era\s+(?:esse|o\s+que))|aconteceu|houve|ocorreu|rolou|mex(?:eu|eram)"
    r"|expli\w+|entender|detalh\w+|justifi\w+|cade|(?:para|de|por)\s+onde|onde\s+foi|passou\s+de"
    r"|saiu\s+d[eo]\s+que|foi\s+de\s+\d|so\s+(?:tenho|tem|restou|sobrou)"
    r"|era\b.*\b(?:e|esta|ficou|virou)\s+outr[ao])"
)
# "não para de cair" é mudança; "não caiu" não é. "é descontado" é regra, não relato.
_NOT_DENIED = r"(?<!\bnao )(?<!\bnem )(?<!\bnao se )"
_CHANGE = re.compile(
    rf"{_NOT_DENIED}\b{_PAST}\b|{_NOT_DENIED}(?<!\be )\b{_GOING}\b|\b{_NOUN}\b"
    rf"|{_NOT_DENIED}\b(?:esta|ficou|veio|anda|parece|aparece|estao|tao|bem|muito|por\s+que)\s+(?:\w+\s+){{0,2}}?{_ODD}\b"
    rf"|{_NOT_DENIED}\b{_MORE_OR_LESS}|\b{_PUZZLE}\b"
    rf"|\b(?:faz|fez|fizeram|ter|tenha|para\s+de|comecou\s+a|anda\s+a)\b.*\b{_INFINITIVE}\b"
)
# Lançamentos. Junto de uma compra, a pergunta é sobre ela.
_FLOW = re.compile(
    rf"{_NOT_DENIED}\b(?:(?:entr|tir|descont|debit|retir|lanc|credit|consum|rend|lev|gast|torr|acab"
    r"|deposit|coloc)(?:ou|iu|aram|iram)|sa(?:iu|iram|indo)|com(?:eu|eram)|aparec(?:eu|eram)|recebi|recebeu\s+(?:mais|menos)|(?:tir|descont|debit|entr)ando)\b"
    rf"|{_NOT_DENIED}(?<!\be )\b(?:descontad|debitad|lancad|creditad|retirad)[ao]s?\b"
    r"|\b(?:desconto|debito)\s+(?:foi\s+|e\s+)?ess[ea]\b"
)
_SALDO = r"(?:saldos?)"
_CASH = r"(?:dinheiro|grana|creditos?|disponivel)"
# "número do cartão" não é dinheiro; "número na carteira" é.
_FIGURE = r"(?:valor|valores|quantia|total|montante|numero(?!\s+d[ao]))"
_MONEY = rf"(?:{_CASH}|{_FIGURE})"
_BOX = (
    r"(?:carteiras?|cartao|cartoes|vales?|vr|va|beneficios?|tickets?|vouchers?|auxilio|conta|flex)"
)
_MINE = r"(?:meus?|minhas?)"
_OF = r"(?:(?:o|os|a|as|no|nos|na|nas|do|dos|da|das|de|em|com|ao|meus?|minhas?)\s+){0,3}"
# O que cartão e carteira podem sofrer sem que o assunto seja dinheiro: mudar, sumir, cair.
_BOX_CHANGE = re.compile(
    r"\b(?:(?:diminu|reduz)iu|(?:baix|aument|zer|evapor|mex|acab|despenc)(?:ou|eu|aram|eram)"
    r"|(?:encolh|emagrec|cresc|derret)eu|zerad[ao]|vazi[ao]|(?:esta|ficou|veio)\s+(?:\w+\s+)?(?:menor|maior))\b"
    r"|\bperd(?:eu|eram)\b|\b(?:no|perto\s+do)\s+fim\b|\brendeu\b"
    rf"|\b{_MORE_OR_LESS}|\bmoviment\w+|\blancamentos?\b"
)
_ALLOWANCE = re.compile(
    rf"\b(?:sumiu|evaporou|desapareceu|caiu|cade|onde\s+(?:\w+\s+){{0,2}}?(?:foi|foram|parou|indo))\s+(?:parar\s+)?{_OF}(?:vales?|vr|va|beneficios?|auxilio)\b"
    rf"|\b(?:vales?|vr|va|beneficios?|auxilio)\b(?:\s+\w+){{0,3}}?\s+(?:sumiu|caiu|subiu|desapareceu)\b"
)
# Valor solto: o valor mudou, ou caiu um valor. "O restaurante aumentou o valor" é outra coisa.
_FIGURE_CHANGED = re.compile(
    rf"\b{_FIGURE}\b.*(?:{_CHANGE.pattern})"
    rf"|(?:^|{_NOT_DENIED}\b(?:por\s+que|que|ontem|hoje)\s+)\W*(?:caiu|sumiu|entrou|saiu|apareceu)\s+(?:um|uns|o|esse)\s+{_FIGURE}\b"
)
# Sem objeto nenhum: "tinha mais ontem", "tinha 300 no vale e agora tem 120".
_WHEN = (
    r"(?=\s*(?:$|[,.?!;]|(?:do|de)\s+que\b|n[ao]s?\b|ontem|antes|hoje|agora|semana|segunda|terca"
    r"|quarta|quinta|sexta|sabado|domingo|por\s+que|e\b))"
)
_COMPARED = re.compile(
    rf"{_NOT_DENIED}\b(?:tinha|havia|estou\s+com|estava\s+com|fiquei\s+com|sobrou)\s+(?:(?:bem|muito|um|pouco)\s+){{0,2}}(?:mais|menos){_WHEN}"
    rf"|\btinha\b.*\b{_BOX}\b.*\b(?:agora|hoje)\s+(?:so\s+)?(?:tem|tenho|esta|sobrou)\b"
)

# Recusa, falha, pendência, regra, previsão, conselho, ordem e gasto por categoria seguem o
# caminho que já tinham.
_OTHER_TOPIC = re.compile(
    r"\b(?:recus\w*|negad[ao]s?|negou|reprov\w*|barr(?:ou|aram|ad[ao])|bloque\w*|insuficiente"
    r"|falh(?:ou|aram)|(?:deu|deram|dando|com)\s+(?:um\s+|uma\s+)?(?:erro|falha)"
    r"|nao\s+(?:foi\s+|foram\s+)?(?:pass|aprov|autoriz|conclu|finaliz|aceit)\w*"
    r"|pendentes?|pendencias?|regras?|regulamento|politica|vai|vao|vou|devo|deveria(?!\s+ter)"
    r"|como\s+(?:faco|posso|aumento|ter|conseguir)|quanto\s+(?:\w+\s+){0,3}(?:gast\w+))\b"
    r"|\bpod(?:e|em)\s+(?!(?:me|detalh|expli|mostr|dizer|ver|conferir|olhar))"
    r"|\b(?:precisa|expira|acumula|calculad[ao]|quanto\s+tempo|se\s+eu|que\s+dia)\b|^\W*quando\b"
    r"|\bacontece\b|^\W*(?:coloca|coloque|adicion\w+|aument[ae]|deposit[ae]|recarreg\w+|bot[ae])\b"
)
# Aqui "valor", "cartão" e "carteira" costumam ser da compra, do limite ou da norma.
_PURCHASE = re.compile(
    r"\b(?:compras?|comprei|pagamentos?|pagar|paguei|pedidos?|maquininha|estorn\w*|reembols\w*"
    r"|transac\w*|tent(?:ei|ou|ativas?)|cobr(?:ou|aram|ad[ao]|anca)|lojas?|codigos?|limites?"
    r"|taxas?|precos?|produtos?|maxim[ao]|minim[ao]|aceit\w*|duas\s+vezes|senha|categorias?"
    r"|nome|troquei)\b"
)
# "meu saldo ..." sem veto nem consulta simples já é pergunta sobre o próprio saldo.
_MY_SALDO = re.compile(rf"\b{_MINE}\s+{_SALDO}\b|\bsem\s+{_SALDO}\b|\b{_SALDO}\s+(?:mais|menos)\b")
_USE = re.compile(
    r"\b(?:da\s+para|us(?:o|ar|ei)|serve|cobre|dura|durar|gastar|ter|transferir|passar|quero|ate\s+quando)\b"
)
_LOOKUP = re.compile(
    rf"\btem\s+{_SALDO}\b|^\W*{_SALDO}\s+{_OF}(?:{_BOX}\s*|refeicao\s*|alimentacao\s*)+\W*$"
    rf"|\bqual\s+(?:o\s+)?(?:valor|total)\s+(?:eu\s+)?tenho\b|"
    rf"\bqua(?:l|is)\s+(?:(?:e|era|sao|esta|o|os|a|sendo)\s+){{0,3}}(?:{_MINE}\s+)?{_SALDO}\b"
    rf"|\bquanto\s+(?:\w+\s+){{0,3}}?(?:tenho|tem|sobrou|resta|restou|sobra)\b[^.?!]*\b(?:{_SALDO}|{_BOX})\b"
    r"|\bquanto\s+(?:(?:de|saldo|dinheiro|credito|eu|ainda)\s+){0,4}(?:tenho|sobrou|resta|restou)\s*(?:$|[?.!,]|agora|hoje|ainda)"
    rf"|\b(?:onde|como)\s+(?:eu\s+)?(?:\w+\s+)?(?:vejo|ver|consult\w+|acho|encontro|olho|acompanho|confiro|aparece|fica)\s+{_OF}{_SALDO}\b"
    rf"|\b(?:mostr\w+|exib\w+|consult\w+|ver|veja|ve|diga|diz|fala|informe|passa)\s+(?:me\s+)?{_OF}{_SALDO}\b"
    rf"|^\W*(?:{_MINE}\s+)?{_SALDO}(?:\s+(?:atual|disponivel|agora|hoje))?\W*$"
    rf"|\b{_SALDO}\b[^.?!,]*\bnao\s+(?:se\s+)?{_PAST}\b|\bnao\s+{_PAST}\s+{_OF}{_SALDO}\b"
    rf"|\b{_SALDO}\b[^.?!,]*\b(?:continua|segue|permanece|esta|ficou|e)\s+(?:(?:o|no|a)\s+)?(?:igual|mesm[ao]|iguais)\b"
)

_THIRD_PARTY = re.compile(
    r"colegas?|equipe|funcionari[ao]s?|colaborador(?:a|es|as)?|marido|espos[ao]|"
    r"filh[ao]s?|mae|pai|pais|irmaos?|irmas?|amig[ao]s?|chefe|namorad[ao]|vizinh[ao]|"
    r"clientes?|usuari[ao]s?|outr[ao]s?|del[ea]s?|gestor(?:a|es)?|gerentes?|supervisor(?:a)?|"
    r"diretor(?:a)?|estagiari[ao]s?|tod[ao]s|ti[ao]s?|prim[ao]s?|sogr[ao]|noiv[ao]|"
    r"companheir[ao]|cunhad[ao]|setor|departamento|time|filial|turma|pessoal"
)
_OBJECT = rf"(?:{_SALDO}|{_MONEY}|{_BOX})"
# De quem é: só o trecho logo depois do objeto, até o verbo ou outra oração.
_OWNER_PART = re.compile(
    rf"\b{_OBJECT}(?=((?:\s+(?!(?:{_PAST}|e|mas|que|porque|se|depois|quando|desde|apos|por|esta|nao)\b)"
    r"[^\W\d_]+){1,8}))"
)
_OWNER = re.compile(
    r"\b(?:(?P<link>d[aeo]s?)\s+(?P<mine>(?:meus?|minhas?)\s+)?(?P<word>[^\W\d_]+)"
    r"|(?P<pronoun>del[ea]s?))\b"
)
_GROUP = re.compile(
    r"\b(?:setor|departamento|equipe|filial|turma|funcionarios|colaboradores)\b"
    r"|\b(?:n|d)[aeo]s?\s+(?:(?:meu|nosso|todo|o)\s+){0,2}(?:time|pessoal)\b"
    r"|\bquem\s+(?:n|d)[ao]s?\b"
    r"|\btod[ao]s\s+(?:as|os)\s+(?:contas|usuarios|pessoas|clientes)\b"
    r"|\b(?:todo\s+mundo|cada\s+(?:um|uma|pessoa|funcionario|colaborador))\b"
)
# "a Maria está com menos saldo", "quanto o João tem": o dono é o sujeito.
_SUBJECT = re.compile(
    r"\b(?:o|a|os|as|meu|minha)\s+(?P<word>[^\W\d_]+)\s+(?:"
    r"(?:esta|ficou|tem|tinha|perdeu|recebeu)\s+(?:com\s+)?(?:(?:bem|muito|um|pouco)\s+){0,2}"
    r"(?:mais|menos|saldo|dinheiro)\b|tem\s+(?:de|no|na)\b)"
)
# Pessoa citada sem "meu saldo" é a dona provável: "minha filha está sem saldo". Quem só relata
# ("meu gestor disse que") não é.
_PERSON = re.compile(
    r"\b(?:o|a|os|as|um|uma|meus?|minhas?|seu|sua)\s+(?!outr|tod|time\b|pessoal\b|clientes?\b|usuari)"
    rf"(?:{_THIRD_PARTY.pattern})\b"
    r"(?!\s+(?:\w+\s+)?(?:disse|diz|falou|avisou|perguntou|pergunta|quer|mandou|explicou|comentou)\b)"
)
_NOT_A_PERSON = frozenset(
    "conta contas carteira carteiras cartao cartoes vale vales ticket tickets auxilio beneficio "
    "beneficios refeicao alimentacao vr va app aplicativo restaurante mercado almoco jantar "
    "lanche estorno estornos credito creditos debito compra compras loja lojas empresa rh hoje "
    "ontem semana mes dia nada saldo saldos dinheiro grana valor valores total numero voucher "
    "flex combustivel cultura mobilidade transporte saude premio premiacao bonus salario "
    "ultimo ultima ultimos ultimas primeiro primeira ano inicio comeco fim final meio periodo "
    "jeito que feriado natal ferias firma trabalho sistema site celular banco programa plano "
    "cafe padaria posto farmacia supermercado feira lanchonete cinema viagem minha meu minhas "
    "meus nosso nossa mesmo mesma segunda terca quarta quinta sexta sabado domingo dias "
    "pagamento extrato demo".split()
)


def _someone_else(text: str, own: bool, names: frozenset[str]) -> bool:
    """Dono desconhecido depois de "do" conta como outra pessoa: na dúvida, não mostra a conta."""
    for part in _OWNER_PART.finditer(text):
        for owner in _OWNER.finditer(part[1]):
            word = owner["word"] or owner["pronoun"]
            if _THIRD_PARTY.fullmatch(word):
                return True
            if owner["mine"] or word in _NOT_A_PERSON:
                continue
            # "de repente", "de novo": depois de "de", só nome com maiúscula.
            if owner["link"] != "de" or word in names:
                return True
    for subject in _SUBJECT.finditer(text):
        word = subject["word"]
        if _THIRD_PARTY.fullmatch(word) or not (
            word in _NOT_A_PERSON or re.fullmatch(_OBJECT, word)
        ):
            return True
    return not own and bool(_GROUP.search(text) or _PERSON.search(text))


def _about_saldo(sentence: str, purchase: bool) -> bool:
    """Saldo e mudança na mesma oração. Em "a compra caiu e eu tinha saldo" não estão."""
    clauses = re.split(r",|\b(?:e|mas|porem)\s+(?!hoje\b|agora\b)", sentence)
    return any(
        re.search(rf"\b{_SALDO}\b", part)
        and (_CHANGE.search(part) or (not purchase and _FLOW.search(part)))
        for part in (*clauses, *([sentence] if re.search(r"\bera\b", sentence) else ()))
    )


def _about_money(sentence: str) -> bool:
    def has(pattern: str) -> bool:
        return re.search(rf"\b{pattern}\b", sentence) is not None

    moved = _FLOW.search(sentence) is not None
    return (
        (has(_CASH) and (moved or _CHANGE.search(sentence) is not None))
        or _FIGURE_CHANGED.search(sentence) is not None
        or (has(_BOX) and (moved or _BOX_CHANGE.search(sentence) is not None))
        or _ALLOWANCE.search(sentence) is not None
    )


def balance_question(question: str) -> BalanceQuestion | None:
    """Na dúvida devolve None e a pergunta segue o caminho das tentativas.

    A resposta é sempre do titular do token, então errar a pessoa não expõe dado alheio.
    """
    text = _normalize(question)
    if _OTHER_TOPIC.search(text):
        return None
    purchase = _PURCHASE.search(text) is not None
    sentences = re.split(r"[.?!;\n]+", text)
    about = any(_about_saldo(s, purchase) for s in sentences)
    if not about:
        # "meu total subiu" vale mesmo que outra frase cite a compra; "o valor subiu", não.
        mine = re.compile(rf"\b{_MINE}\s+(?:{_MONEY}|{_BOX})\b")
        about = any(
            _about_money(s)
            for s in sentences
            if not _PURCHASE.search(s) and (not purchase or mine.search(s))
        ) or (not purchase and _COMPARED.search(text) is not None)
    if not about:
        if purchase:
            return None
        if not _LOOKUP.search(text):
            if not _MY_SALDO.search(text) or _USE.search(text):
                return None
            about = True
    names = frozenset(
        _normalize(word) for word in re.findall(r"(?<=[^\W\d_] )[A-ZÀ-Þ][a-zà-ÿ]+", question)
    )
    if _someone_else(text, bool(re.search(rf"\b{_MINE}\s+{_OBJECT}\b", text)), names):
        return BalanceQuestion.OTHERS
    return BalanceQuestion.OWN if about else BalanceQuestion.LOOKUP
