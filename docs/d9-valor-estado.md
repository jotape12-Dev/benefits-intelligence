# Confirmação de uma tentativa por valor ou estado (D9)

O texto da pergunta ajuda a conferir se a pessoa escolheu a tentativa certa. Os fatos financeiros vêm da leitura autorizada no Java. Quando os dados divergem, o serviço pede confirmação com `NEEDS_SELECTION` e `SELECT_ATTEMPT`, sem revelar motivo ou estado. Sem valor ou instante para montar o candidato, responde que faltam evidências.

## Princípio: custo assimétrico

Pedir uma confirmação desnecessária custa uma interação. Explicar a tentativa errada pode levar a pessoa a agir com base em uma informação financeira que não corresponde à sua compra. Na dúvida sobre a quem se refere uma afirmação plausível de valor ou estado divergente, o serviço deve pedir confirmação. Os testes de cada filtro incluem situações próximas em que a divergência precisa continuar visível.

## Valor ilegível em tentativa explícita

Quando a solicitação contém `attemptId`, o serviço só examina o registro autorizado. Se o parser descarta uma sequência ilegível com marcador monetário associado (`R$`, real, reais, centavo ou centavos), o serviço pede confirmação antes de explicar a decisão. Retorna `NEEDS_SELECTION` e `SELECT_ATTEMPT` com o candidato autorizado. A mensagem informa que não foi possível interpretar o valor. Não afirma que houve divergência nem revela estado ou motivo.

Mesmo um numeral por extenso bem formado com marcador monetário conta como ilegível se o parser não reconhece uma palavra vizinha e descarta a sequência. Isso também vale para saldo e taxa.

Uma quantia legível na mesma pergunta não cancela o pedido de confirmação. Se faltar a data da tentativa ou o valor registrado, o contrato impede montar um candidato. Nesse caso, o serviço retorna `INSUFFICIENT_EVIDENCE` sem explicar a decisão.

Sem `attemptId`, inclusive quando um filtro encontra uma única tentativa, o descarte por si só não aciona essa regra. As demais verificações da D9 continuam valendo. “Mil desculpas” não tem marcador monetário. Uma quantia válida em outra frase não transforma essa expressão em uma quantia ilegível.

## Valor

O comparador usa centavos inteiros. Após R$, aceita também um único ponto seguido de um ou dois dígitos como separador decimal em quantia de compra simples. Três dígitos continuam indicando milhar. Com unidade adicional ou indicação de saldo ou taxa, conserva a confirmação por formato ambíguo. Um dígito depois da vírgula representa décimos de real. Em “sete centavos”, representa sete centavos. A interpretação por extenso aceita dois grupos de até três dígitos separados por “mil”, com ou sem a conjunção antes do último grupo. O primeiro grupo omitido vale um. O limite por extenso é 999.999 reais, mais a fração em centavos.

O parser verifica as palavras vizinhas à sequência numérica, inclusive além da conjunção “e”. Uma palavra desconhecida junto a um numeral por extenso pode ser parte do número mal grafada. Nesse caso, descarta a leitura, inclusive em centenas e dezenas. Descarta grupos malformados, multiplicadores fracionários e escalas ambíguas, evitando comparar apenas um fragmento. Uma unidade monetária pode ter flexão informal, duas letras adjacentes trocadas ou, em “centavo” e “centavos”, uma omissão interna. Números decimais sem símbolo de moeda precisam de contexto de compra ou de aparecer isolados.

A leitura descarta a quantia inteira quando há vírgula entre palavras numéricas, inclusive com espaço antes da vírgula (“seis mil , trezentos reais”), ou entre reais e centavos (“trinta e um reais, quarenta centavos”). Também descarta milhares agrupados com espaço depois de `R$` e a continuação “reais e” seguida de número sem unidade. A vírgula decimal e o ponto de milhar permanecem válidos, assim como os centavos com unidade explícita.

Marcadores próximos ao valor permitem separar estimativas, saldo, troco, taxas, notas, diferenças, parcelas, preços unitários e totais de várias compras. “Soma da compra”, “total”, “ao todo” e “valor cobrado” podem identificar uma única tentativa. “Soma das compras” indica várias operações. Na construção “ficou X reais mais cara”, X representa a diferença de preço. O comparador continua verificando o preço da compra quando ele aparece na mesma frase.

## Estado

Com evento e instante de leitura, a regra compara aprovação, recusa e estorno concluído. Os três conflitam com confirmação pendente, expirada ou esgotada. Uma aprovação anterior é compatível com estorno registrado. A regra procura distinguir pedidos de estorno de relatos de conclusão. A regra procura uma afirmação ligada à compra, pagamento, cartão, transação ou tentativa. Admite também construções curtas com sujeito implícito. Uma pergunta pelo motivo pode pressupor um estado, inclusive com abreviações como “pq” e “por q”. Uma pergunta neutra sobre o estado não o afirma. Um verbo sem objeto explícito pode descrever a tentativa escolhida. Um pronome isolado pode se referir à transação ou ao pagamento. O filtro procura sinais de posse por outra pessoa, de crença explícita ou de um objeto diferente, como um cupom. Um local ou uma refeição também podem qualificar a compra.

## Limites conhecidos

- Pedidos, expectativas e negações fora dos padrões reconhecidos podem provocar confirmação indevida. Possessivos entre o estorno e o verbo podem ocultar um estorno concluído.
- Verbos de decisão podem fazer o parser interpretar como dinheiro uma quantidade de pontos ou um numeral isolado como “mil”.
- Fontes conflitantes, como o aplicativo mostrar aprovação e a loja informar recusa, exigem interpretação de quem afirmou o quê.
- Não há reconstrução da sequência temporal em relatos como “primeiro recusou, depois aprovou”.
- O vocabulário de estado é fechado. A regra reconhece flexões específicas dos radicais `aprov`, `recus`, `neg`, `rejeit` e `estorn`. “Não autorizou”, “a compra não passou”, “bloquearam”, “deu negativa”, “barrada”, “liberada” e “deu recusa” não são detectadas como afirmações de estado. O impacto dessas lacunas depende de avaliação independente.
- A lista de prenomes foi retirada. Um nome próprio pode identificar um estabelecimento. Para excluir uma compra de terceiro, o filtro procura posse explícita, parentesco ou vínculo pessoal. Na dúvida sobre o nome, pede confirmação se houver divergência.
- A detecção depende de reconhecer a sequência numérica e um marcador próximo. Uma grafia inteiramente desconhecida pode não gerar sequência. Um símbolo distante ou isolado pode ficar sem associação. Não há correção por aproximação.
- Um valor legível identificado como saldo, taxa ou troco continua fora da comparação da compra. Um valor monetário ilegível pode exigir confirmação mesmo se a pessoa se referia a um desses itens.
- A interpretação é heurística. Possessivos ambíguos, vários eventos na mesma frase, marcadores distantes da quantia e grafias fora da gramática podem causar confirmações indevidas ou divergências não detectadas.

Os testes unitários usam dados fictícios. Os casos de API em `tests/unit/test_orchestrator.py` usam `post()` com transporte ASGI em memória e `FakeJavaClient`. Não há nova medição congelada. A melhora real só poderá ser comprovada por um conjunto inédito.
