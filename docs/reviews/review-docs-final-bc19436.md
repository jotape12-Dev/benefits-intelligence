# Revisão `docs/final@fef0711`

## Veredito: aprovado com uma correção (MÉDIA) em `make eval-offline`

`app/`, `fixtures/` e `migrations/` sem diferença contra a `main`.

## Achado
- **MÉDIA, verificado:** SIGTERM ou SIGHUP (fechar o terminal, cancelar um job) deixa o PostgreSQL temporário rodando. O `finally` de `evals/dev.py:postgres` só cobre saída normal, exceção e Ctrl-C. Reproduzido com sinal ao grupo do `make`: sobrou 1 contêiner em cada caso; Ctrl-C limpou. Contraria "remove o contêiner ao terminar" no README. Correção sugerida: converter SIGTERM e SIGHUP em `SystemExit` enquanto o contêiner existir. SIGKILL não é tratável.

## Executado
- `eval-offline` duas vezes, a segunda com variáveis hostis (`AI_MODE=live`, `DATABASE_URL` e `HTTP_PROXY` inválidos, `TZ`): saída idêntica byte a byte; só `dev` (30 casos), Java simulado e replay declarados; nenhum ID de `test` no resumo.
- `eval-live` sem opt-in e com `EVAL_LIVE=true`: recusa sem criar contêiner. Com `EVAL_LIVE=1`: passou, C com Macro-F1 0,939 e contingência 1/30.
- `tests/unit` passou.
- GIF: 4 quadros vistos um a um e lidos por OCR; dados fictícios, sem JWT, e-mail, senha, código ou caminho pessoal.
- README: links relativos ok; números do v5 e do D15 conferem; repositório Python privado, Java e iOS públicos sem `dbc956c` e `36e59f2`.

## Ressalvas baixas
- No offline, C tem contingência de 26/30: o replay quase não exercita o caminho do modelo, e as métricas de C repetem B.
- `docs/product-validation.md` cita `docs/review-final-a384c38.md` de `feat/spec-review`, arquivo ausente na entrega.
- A origem das capturas em `36e59f2` não é verificável pela imagem; os horários (19:52 e 20:08) são anteriores ao commit (20:09), o que é compatível.
