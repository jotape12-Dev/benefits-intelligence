# Barreira de credencial

Duas camadas, ambas por regra e antes de qualquer envio ao modelo.

1. **Barreira** (`guard_model_input`): credencial anunciada ou em formato conhecido recebe 422. Cobre algarismos, dígitos por extenso ou com separador incomum, abreviações (`pwd`, `psw`), nomes compostos (`access_token=`) e frases como "o código que recebi foi …".
2. **Máscara** (`mask_opaque`): no que passou, todo trecho com cara de identificador vira `{{ID}}` na classificação de intenção, na segunda verificação e no embedding. Vale para letra com dígito, símbolo no meio da palavra, quatro ou mais dígitos que não sejam ano, data, hora ou preço, e quatro ou mais dígitos ditados.

A máscara não decide se o trecho é credencial e não gera 422. A busca textual, no banco local, usa a pergunta original.

## O que ainda passa e chega ao modelo

- Senha feita só de palavras comuns, sem `:`, `=`, `é` ou aspas: "use a senha barco azul".
- Palavra seguida de número por extenso: "senha barco setenta e sete".
- Dígitos ditados sem espaço ("tresoitoum"), menos de três com anúncio, ou menos de quatro sem anúncio.
- Descrição em prosa: "começa com nove e termina com quatro".
- Outros idiomas além de português e inglês.

Letras trocadas ou espaçadas no anúncio ("s3nha", "s e n h a") escapam da barreira; o valor só é mascarado se tiver cara de identificador.

## Recusas indevidas conhecidas

- "o app pede pin: isso é normal?" recebe 422, como antes, porque a regra não distingue `:` de pergunta.
- Seis ou mais dígitos em sequência recebem 422 mesmo sem anúncio, agora também por extenso.
- "código" seguido de três ou mais dígitos ditados recebe 422, salvo código de loja, erro, produto e semelhantes.
