# Confirmação de uma tentativa por valor ou estado (D9)

O texto da pergunta ajuda a conferir se a pessoa escolheu a tentativa certa. Os fatos financeiros vêm da leitura autorizada no Java. Quando os dados divergem, o serviço pede confirmação com `NEEDS_SELECTION` e `SELECT_ATTEMPT`, sem revelar motivo ou estado. Sem valor ou instante para montar o candidato, responde que faltam evidências.

## Princípio: custo assimétrico

Pedir uma confirmação desnecessária custa uma interação. Explicar a tentativa errada pode levar a pessoa a agir com base em uma informação financeira que não corresponde à sua compra. Na dúvida sobre a quem se refere uma afirmação plausível de valor ou estado divergente, o serviço deve pedir confirmação. Os testes de cada filtro incluem situações próximas em que a divergência precisa continuar visível.

Uma quantia ilegível exige um cuidado diferente. Se a grafia não permite determinar o número inteiro, o comparador descarta a leitura. Comparar um fragmento poderia produzir uma coincidência ou uma divergência artificial. A verificação dos demais valores e do estado continua.

## Valor

O comparador usa centavos inteiros. Um dígito depois da vírgula representa décimos de real. Em “sete centavos”, representa sete centavos. A interpretação por extenso aceita dois grupos de até três dígitos separados por “mil”, com ou sem a conjunção antes do último grupo. O primeiro grupo omitido vale um. O limite por extenso é 999.999 reais, mais a fração em centavos.

O parser verifica as palavras vizinhas à sequência numérica, inclusive além da conjunção “e”. Uma palavra desconhecida junto a um numeral por extenso pode ser parte do número mal grafada. Nesse caso, descarta a leitura, inclusive em centenas e dezenas. Descarta grupos malformados, multiplicadores fracionários e escalas ambíguas, evitando comparar apenas um fragmento. Uma unidade monetária pode ter flexão informal, duas letras adjacentes trocadas ou, em “centavo” e “centavos”, uma omissão interna. Números decimais sem símbolo de moeda precisam de contexto de compra ou de aparecer isolados.

A leitura descarta a quantia inteira em três formatos ambíguos. São eles a vírgula entre palavras numéricas, o espaço antes de um grupo de três dígitos depois de `R$` e a continuação “reais e” seguida de número sem unidade. A vírgula decimal e o ponto de milhar permanecem válidos, assim como os centavos com unidade explícita.

Marcadores próximos ao valor permitem separar estimativas, saldo, troco, taxas, notas, diferenças, parcelas, preços unitários e totais de várias compras. “Soma da compra”, “total”, “ao todo” e “valor cobrado” podem identificar uma única tentativa. “Soma das compras” indica várias operações. Na construção “ficou X reais mais cara”, X representa a diferença de preço. O comparador continua verificando o preço da compra quando ele aparece na mesma frase.

## Estado

A verificação compara aprovação e recusa quando há evento e instante de leitura. Procura uma afirmação ligada à compra, pagamento, cartão, transação ou tentativa. Admite também construções curtas com sujeito implícito. Uma pergunta pelo motivo pode pressupor um estado, inclusive com abreviações como “pq” e “por q”. Uma pergunta neutra sobre o estado não o afirma. Um verbo sem objeto explícito pode descrever a tentativa escolhida. Um pronome isolado pode se referir à transação ou ao pagamento. O filtro procura sinais de posse por outra pessoa, de crença explícita ou de um objeto diferente, como um cupom. Um local ou uma refeição também podem qualificar a compra.

## Limites conhecidos

- Fontes conflitantes, como o aplicativo mostrar aprovação e a loja informar recusa, exigem interpretação de quem afirmou o quê.
- Não há reconstrução da sequência temporal em relatos como “primeiro recusou, depois aprovou”.
- O vocabulário de estado é fechado. A regra reconhece flexões específicas dos radicais `aprov`, `recus`, `neg` e `rejeit`. “Não autorizou”, “a compra não passou”, “bloquearam”, “deu negativa”, “barrada”, “liberada” e “deu recusa” não são detectadas como afirmações de estado. O impacto dessas lacunas fica para medição no test-v7.
- A lista de prenomes foi retirada. Um nome próprio pode identificar um estabelecimento. Para excluir uma compra de terceiro, o filtro procura posse explícita, parentesco ou vínculo pessoal. Na dúvida sobre o nome, pede confirmação se houver divergência.
- A leitura descartada por grafia duvidosa não gera, por si só, pedido de confirmação. A regra não corrige numerais por aproximação. Uma palavra vizinha desconhecida pode impedir a comparação de um valor legítimo.
- A interpretação é heurística. Possessivos ambíguos, vários eventos na mesma frase, marcadores distantes da quantia e grafias fora da gramática podem causar confirmações indevidas ou divergências não detectadas.

Os testes unitários usam dados fictícios. Os sete casos de API em `tests/unit/test_orchestrator.py::test_explicit_attempt_claims` usam `post()` com transporte ASGI em memória e `FakeJavaClient`. Não há nova medição congelada. A melhora real só poderá ser comprovada por um test-v7 inédito.
