import re

# Tokens apenas alfanuméricos com acentuação latina (previne qualquer sintaxe especial de tsquery)
_TOKEN_RE = re.compile(r"[a-zà-öø-ÿ0-9]+", re.IGNORECASE)

# Stopwords e termos genéricos demais para consulta FTS com operador OR.
# Termos fora de escopo (ex.: "combustível", "farmácia", "saque", "cartão") não devem
# casar por palavras genéricas como "posso", "usar", "cartão", "compra", "benefício".
_PT_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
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
        "cartao",
        "cartão",
        "com",
        "como",
        "compra",
        "compras",
        "conta",
        "da",
        "das",
        "de",
        "dela",
        "dele",
        "deles",
        "depois",
        "dinheiro",
        "do",
        "dos",
        "e",
        "ela",
        "ele",
        "eles",
        "em",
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
        "fazer",
        "foi",
        "funciona",
        "hoje",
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
        "na",
        "nao",
        "não",
        "nas",
        "nem",
        "no",
        "nos",
        "nós",
        "num",
        "numa",
        "o",
        "ontem",
        "os",
        "ou",
        "para",
        "passa",
        "passar",
        "passaram",
        "passou",
        "pela",
        "pelo",
        "pode",
        "poderia",
        "por",
        "porque",
        "porquê",
        "posso",
        "pra",
        "preciso",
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
        "ser",
        "seu",
        "seus",
        "significa",
        "sistema",
        "so",
        "só",
        "sobre",
        "sua",
        "suas",
        "ta",
        "tá",
        "tambem",
        "também",
        "tem",
        "tenho",
        "ter",
        "tinha",
        "tipo",
        "toda",
        "todas",
        "todo",
        "todos",
        "um",
        "uma",
        "umas",
        "uns",
        "usar",
        "uso",
        "vai",
        "valor",
        "valores",
        "voce",
        "você",
    }
)


def extract_search_terms(query: str) -> list[str]:
    """Extrai termos significativos e seguros para `to_tsquery('portuguese', ...)`."""
    seen: set[str] = set()
    terms: list[str] = []
    for raw_token in _TOKEN_RE.findall(query.lower()):
        if raw_token.isdigit():
            continue
        if len(raw_token) < 3:
            continue
        if raw_token in _PT_STOPWORDS:
            continue
        if raw_token not in seen:
            seen.add(raw_token)
            terms.append(raw_token)
    return terms


def build_portuguese_tsquery(query: str) -> str | None:
    """Constrói expressão `tsquery` segura com operador OR entre termos significativos.

    Retorna `None` se não houver termos úteis (ex.: pergunta vazia ou só stopwords/números).
    """
    terms = extract_search_terms(query)
    if not terms:
        return None
    return " | ".join(terms)
