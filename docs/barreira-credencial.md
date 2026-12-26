# Barreira de credencial

Duas camadas, ambas por regra e antes de qualquer envio ao modelo.

1. **Barreira** (`guard_model_input`): credencial anunciada ou em formato conhecido recebe 422. Cobre algarismos, inclusive em lista logo depois do anúncio ("o código é 4, 9, 2 e 1"), dígitos por extenso ou com separador incomum, código de 3 dígitos do cartão, abreviações (`pwd`, `psw`), nomes compostos (`access_token=`) e frases como "o código que recebi foi …".
2. **Máscara** (`mask_opaque`): no que passou, todo trecho com cara de identificador vira `{{ID}}` na classificação de intenção, na segunda verificação e no embedding. Vale para letra com dígito, símbolo no meio da palavra, quatro ou mais dígitos que não sejam ano, data, hora ou preço, e quatro ou mais dígitos ditados ou em lista.

A máscara não decide se o trecho é credencial e não gera 422. A busca textual, no banco local, usa a pergunta original.

A mesma barreira vale para o texto do **relato de problema do app** (`app_reports`): tudo o que recebe 422 aqui também é recusado lá.

## O que ainda passa e chega ao modelo

- Senha feita só de palavras comuns:
  - sem ligação com o anúncio: "use a senha barco azul";
  - com "é", quando a frase continua ("a senha da conta é barco azul"), termina em "?" ou a palavra tem forma de adjetivo ("a senha da conta é querida").
- Palavra seguida de número por extenso: "senha barco setenta e sete".
- Dígitos ditados sem espaço ("tresoitoum"), menos de três com anúncio, ou menos de quatro sem anúncio.
- Lista de algarismos longe do anúncio, ou junto de palavra que conta coisas ("dias", "compras", "paguei", "vezes"). Sem essas palavras, a lista de quatro ou mais dígitos isolados vai mascarada.
- Código de 3 dígitos do cartão dito por outro nome: "o código de trás do cartão é 456", "o número atrás do cartão: 456". `cvv`, `cvc`, "código de segurança" e "código do cartão" são barrados.
- Dois blocos com cara de preço: "o código é 49,21".
- Descrição em prosa: "começa com nove e termina com quatro".
- Tokens só de letras separados por ponto ("token abc.def.ghi").
- Outros idiomas além de português e inglês.

Letras trocadas ou espaçadas no anúncio ("s3nha", "s e n h a") escapam da barreira; o valor só é mascarado se tiver cara de identificador.

## Recusas indevidas conhecidas

- "o app pede pin: isso é normal?" e "a senha é boa" recebem 422, como antes.
- Afirmação curta sobre senha, PIN, token ou CVV pode receber 422, porque a última palavra é lida como o segredo: "o pin do cartão é opcional", "o token do app é gratuito", "o cvv é sigiloso". A lista de adjetivos aceitos é curta. Com "?" no fim, passam. Vale também para o relato do app.
- "o código que aparece na tela é 4021, é erro?" recebe 422: não há como separar um código de erro de um código de confirmação sem o nome.
- Seis ou mais dígitos seguidos, sem vírgula, recebem 422 mesmo sem anúncio, agora também por extenso.
- "código" com quatro ou mais dígitos ditados na mesma pergunta recebe 422, salvo código de loja, erro, produto e semelhantes. Com três, só se vierem sem vírgula ou logo depois do anúncio.

## Efeito da máscara em números comuns

Número de quatro ou mais dígitos sem `R$`, "reais" ou centavos ("gastei 1500") e nomes com dígito ("iphone15", "BR101") viram `{{ID}}`. Pode ser um PIN, e a regra não tem como saber.
