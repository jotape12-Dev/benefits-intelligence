# Confirmação de uma tentativa por valor ou estado (D9)

O texto da pergunta ajuda a conferir se a pessoa escolheu a tentativa certa. Os fatos financeiros vêm da leitura autorizada no Java. Quando os dados divergem, o serviço pede confirmação com `NEEDS_SELECTION` e `SELECT_ATTEMPT`, sem revelar motivo ou estado. Sem valor ou instante para montar o candidato, responde que faltam evidências.

## Valor

O comparador usa centavos inteiros. Um dígito depois da vírgula representa décimos de real. Em “sete centavos”, representa sete centavos. A interpretação por extenso aceita dois grupos de até três dígitos separados por “mil”, com ou sem a conjunção antes do último grupo. O primeiro grupo omitido vale um. O limite por extenso é 999.999 reais, mais a fração em centavos.

O parser consome a sequência numérica inteira antes de validar os milhares. Descarta grupos malformados, multiplicadores fracionários e escalas ambíguas, evitando comparar apenas um fragmento. Uma unidade monetária pode ter flexão informal, duas letras adjacentes trocadas ou, em “centavo” e “centavos”, uma omissão interna. Números decimais sem símbolo de moeda precisam de contexto de compra ou de aparecer isolados.

Marcadores próximos ao valor permitem separar estimativas, saldo, troco, taxas, notas, diferenças, parcelas, preços unitários e totais de várias compras. Uma segunda quantia explicitamente associada à compra ainda pode gerar pedido de confirmação.

## Estado

A verificação compara aprovação e recusa quando há evento e instante de leitura. Procura uma afirmação ligada à compra, pagamento, cartão, transação ou tentativa. Admite também construções curtas com sujeito implícito. Uma pergunta pelo motivo pode pressupor um estado. Uma pergunta neutra sobre o estado não o afirma. Crenças, hipóteses e sinais de que a compra é de outra pessoa reduzem a confiança na afirmação.

## Limites conhecidos

- Fontes conflitantes, como o aplicativo mostrar aprovação e a loja informar recusa, exigem interpretação de quem afirmou o quê.
- Não há reconstrução da sequência temporal em relatos como “primeiro recusou, depois aprovou”.
- Construções nominais como “deu recusa” podem passar sem identificação de estado.
- A interpretação é heurística. Possessivos ambíguos, vários eventos na mesma frase, marcadores distantes da quantia e grafias fora da gramática podem causar confirmações indevidas ou divergências não detectadas.

Os testes unitários usam dados fictícios. Os sete casos de API em `tests/unit/test_orchestrator.py::test_explicit_attempt_claims` usam `post()` com transporte ASGI em memória e `FakeJavaClient`. Não há nova medição congelada. A melhora real só poderá ser comprovada por um test-v7 inédito.
