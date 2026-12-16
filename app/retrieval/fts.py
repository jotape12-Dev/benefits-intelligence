import re

# Tokens apenas alfanuméricos com acentuação latina (previne qualquer sintaxe especial de tsquery)
_TOKEN_RE = re.compile(r"[a-zà-öø-ÿ0-9]+", re.IGNORECASE)

# Normalização de abreviações e formas sem acento frequentes em pt-BR informal (calibrado em dev).
# No PostgreSQL, `to_tsvector('portuguese', ...)` não remove acentos sozinho (`confirmacao` !=
# `confirmação`), portanto normalizar termos canônicos do domínio melhora recall sem abrir FPs.
_PT_NORMALIZATIONS: dict[str, str] = {
    "va": "alimentação",
    "vr": "refeição",
    "alimentacao": "alimentação",
    "refeicao": "refeição",
    "confirmacao": "confirmação",
    "codigo": "código",
    "credito": "crédito",
    "debito": "débito",
    "aceitacao": "aceitação",
    "incompativel": "incompatível",
    "excecao": "exceção",
    "beneficio": "benefício",
    "beneficios": "benefícios",
    "estornam": "estorno",
    "estornar": "estorno",
    "estornada": "estorno",
    "estornado": "estorno",
    "padaria": "padarias",
    "acougue": "açougue",
    "acougues": "açougues",
    "refeitorio": "refeitório",
    "refeitorios": "refeitórios",
    "cafe": "café",
    "cafes": "cafés",
}

# Stopwords e termos coloquiais genéricos calibrados apenas nos casos `split=dev`.
# Trade-off documentado (R1): ampliar verbos/gírias melhora Hit@3 em perguntas informais
# mantendo abstenção (`[]`) em perguntas fora de escopo; casos que dependam de semântica
# profunda (sinônimos fora do léxico) permanecem como justificativa para avaliar M3-C (híbrido).
_PT_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "agora",
        "ai",
        "aí",
        "almoco",
        "almoço",
        "ao",
        "aos",
        "app",
        "aplicativo",
        "aqui",
        "as",
        "ate",
        "até",
        "beneficio",
        "benefício",
        "beneficios",
        "benefícios",
        "caiu",
        "cancelada",
        "cancelado",
        "cartao",
        "cartão",
        "cedo",
        "com",
        "como",
        "completa",
        "compra",
        "compras",
        "concluiu",
        "consigo",
        "conta",
        "conto",
        "da",
        "das",
        "de",
        "deixou",
        "dela",
        "dele",
        "deles",
        "demora",
        "depois",
        "dinheiro",
        "do",
        "dos",
        "e",
        "ela",
        "ele",
        "eles",
        "em",
        "entendi",
        "entre",
        "era",
        "essa",
        "esse",
        "esta",
        "está",
        "estao",
        "estão",
        "este",
        "estou",
        "eu",
        "existe",
        "faltar",
        "fazer",
        "foi",
        "funciona",
        "gerar",
        "grana",
        "hj",
        "hoje",
        "hora",
        "houve",
        "isso",
        "isto",
        "ja",
        "já",
        "la",
        "lá",
        "loja",
        "mais",
        "mas",
        "me",
        "mesmo",
        "meu",
        "meus",
        "minha",
        "minhas",
        "mt",
        "mto",
        "na",
        "nao",
        "não",
        "nas",
        "negou",
        "nem",
        "no",
        "nos",
        "nós",
        "num",
        "numa",
        "o",
        "ontem",
        "oq",
        "os",
        "ou",
        "para",
        "partir",
        "passa",
        "passar",
        "passaram",
        "passei",
        "passou",
        "pede",
        "pedir",
        "pela",
        "pelo",
        "pk",
        "pode",
        "poderia",
        "por",
        "porque",
        "porquê",
        "posso",
        "pq",
        "pra",
        "preciso",
        "pro",
        "q",
        "quais",
        "qual",
        "quando",
        "quanto",
        "que",
        "quem",
        "quero",
        "r",
        "reais",
        "real",
        "saber",
        "se",
        "sem",
        "sendo",
        "ser",
        "seu",
        "seus",
        "significa",
        "sistema",
        "so",
        "só",
        "sobre",
        "sozinho",
        "sua",
        "suas",
        "ta",
        "tá",
        "tambem",
        "também",
        "tava",
        "tb",
        "tbm",
        "tem",
        "tenho",
        "tentei",
        "ter",
        "tinha",
        "tipo",
        "tiver",
        "to",
        "toda",
        "todas",
        "todo",
        "todos",
        "ue",
        "ué",
        "um",
        "uma",
        "umas",
        "uns",
        "usar",
        "uso",
        "vai",
        "valor",
        "valores",
        "vc",
        "vcs",
        "vez",
        "voce",
        "você",
        "voltar",
    }
)


# A vigência já é filtrada por decision_at. Meses não indicam o assunto da norma.
_MONTHS = frozenset(
    "janeiro fevereiro março marco abril maio junho julho agosto "
    "setembro outubro novembro dezembro".split()
)
_EXTRA_AUTH = re.compile(
    r"\b(?:valida[çc][ãa]o|verifica[çc][ãa]o|autentica[çc][ãa]o|confirma[çc][ãa]o)"
    r"\s+(?:extra|adicional|em duas etapas)\b",
    re.IGNORECASE,
)


def extract_search_terms(query: str) -> list[str]:
    """Extrai e normaliza termos significativos e seguros para `to_tsquery('portuguese', ...)`."""
    seen: set[str] = set()
    terms: list[str] = []
    normalized_query = _EXTRA_AUTH.sub("confirmação adicional", query)
    for raw_token in _TOKEN_RE.findall(normalized_query.lower()):
        if raw_token.isdigit() or raw_token in _MONTHS:
            continue
        if raw_token in _PT_STOPWORDS:
            continue
        normalized = _PT_NORMALIZATIONS.get(raw_token, raw_token)
        if len(normalized) < 3:
            continue
        if normalized in _PT_STOPWORDS:
            continue
        if normalized not in seen:
            seen.add(normalized)
            terms.append(normalized)
    return terms


def adaptive_min_term_coverage(num_terms: int) -> float:
    """Cobertura mínima adaptativa calibrada em `split=dev` (R1).

    - 1 termo significativo: exige 100% (o único termo precisa estar no documento).
    - 2 a 3 termos: exige >= 0.50 (evita falsos positivos por 1 termo periférico em OOS
      como 'caixa eletrônico' ou 'aceita farmácia').
    - >= 4 termos: exige >= 0.34 (pelo menos ~2 termos em perguntas mais longas/parafraseadas).
    """
    if num_terms <= 1:
        return 1.0
    if num_terms <= 3:
        return 0.5
    return 0.34


def build_portuguese_tsquery(query: str) -> str | None:
    """Constrói expressão `tsquery` segura com operador OR entre termos significativos.

    Retorna `None` se não houver termos úteis (ex.: pergunta vazia ou só stopwords/números).
    """
    terms = extract_search_terms(query)
    if not terms:
        return None
    return " | ".join(terms)
