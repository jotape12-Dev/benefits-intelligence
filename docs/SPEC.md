# Benefits Intelligence
## Especificação de produto e engenharia para o Maestri

**Edição de 15/12/2026 • Proposta para implementação • Projeto de estudo com dados sintéticos**

> **Instrução de partida para o Maestri.** Leia este arquivo integralmente, confira o estado dos repositórios e execute primeiro os marcos M0 a M4. Entregue uma fatia funcional e reproduzível de diagnóstico de compras, da tentativa no Java até a explicação em português. Em seguida, avance para rede credenciada e iOS na ordem dos marcos, respeitando as dependências. Registre desvios, evidências e pendências por marco. Este documento especifica o trabalho local. Publicar repositórios, mexer na demonstração hospedada, contratar serviços e usar dados externos reais ficam fora desta entrega.

## 1. Tese de produto

Uma pessoa chega ao caixa, tem saldo e a compra falha. O extrato pode não mostrar o que aconteceu. A central recebe um relato incompleto. Se o mesmo problema se repete numa loja, a operação precisa distinguir uma restrição individual de uma possível divergência da rede.

O projeto conecta essas duas decisões. Primeiro, ajudar o colaborador a entender uma tentativa específica. Depois, ajudar uma equipe de operações a investigar padrões sem expor as compras individuais.

| Pessoa | Pergunta | Resultado esperado |
|---|---|---|
| Colaborador | Por que minha compra de R$ 82 não passou? | Motivo verificável, evidência e ação segura, ou pedido de esclarecimento |
| Atendimento | O que já foi confirmado? | Resumo revisável, sem credenciais ou dados excessivos |
| Operação da rede | Qual unidade merece verificação primeiro? | Fila explicável com volume, tendência, relatos e incerteza |
| Responsável técnico | O modelo melhora a experiência? | Comparação reproduzível com regras e mensagens fixas |

**Hipótese principal.** Uma explicação contextual reduz a necessidade de o usuário repetir informações. Medir compreensão e encaminhamento em testes de uso antes de alegar redução de chamados. **Hipótese secundária.** Agregar sinais de falhas e relatos ajuda a priorizar verificações. Validar com incidentes simulados e, futuramente, revisão de operadores.

### Limites do estudo

Dados, estabelecimentos e políticas são fictícios. O estudo cobre alimentação e refeição e não representa parceria ou implantação comercial.

## 2. Escopo e ponto de partida

| Fase | Entrega visível | Limite |
|---|---|---|
| 1 • Transaction Intelligence | API Python, integração Java, avaliação e demo local por roteiro HTTP | Colaborador autenticado, uma tentativa por diagnóstico, português brasileiro |
| 2 • Merchant Intelligence | Painel operacional, relatos agrupados, alertas e alternativas próximas | Rede fictícia, análise em lote, decisão humana |
| 3 • iOS | Tentativas, explicação contextual, mapa e respostas progressivas | Estender o app SwiftUI existente |

O MVP termina em M4. Um aplicativo novo, portal de RH, agente que efetua pagamentos, atendimento por WhatsApp, estorno automático, detecção de fraude, previsão de preços e implantação pública estão fora do MVP. Nenhuma fase autoriza a IA a executar uma operação financeira.

### Base conhecida e inspeção obrigatória

Verificar a revisão efetiva antes de editar. Não fazer reset para alinhar versões.

- [beneficios-api](https://github.com/jotape12-Dev/beneficios-api), referência `f36ead7`. Java 17, Spring Boot, PostgreSQL, Flyway, JWT, carteira por categoria, centavos inteiros, livro-razão imutável, idempotência, estorno e confirmação por código de uso único (OTP). O limite padrão de R$ 200 é configurável. A resposta `202` representa pendência sem débito. A confirmação revalida o saldo. A rotação de refresh já pertence à API Java.
- [beneficios-ios](https://github.com/jotape12-Dev/beneficios-ios), referência `19bb8e2`. SwiftUI, iOS 17+, BeneficiosCore, Keychain e três perfis. Na revisão descrita faltavam tratamento completo de `202`, renovação automática e distinção dos erros de OTP. Validar novamente antes da fase mobile.
- Novo projeto local sugerido `benefits-intelligence`, independente dos dois repositórios. Python, FastAPI, PostgreSQL e busca vetorial com pgvector. Usar PostGIS na fase 2 se justificar a busca geográfica. Registrar versões compatíveis no arquivo de dependências travadas.

O histórico informa 118 testes Java e 102 no iOS naquela revisão. Rodar as suítes atuais e registrar resultados próprios. As contagens históricas não são metas.

Na preparação deste briefing, os clones locais estavam em `../beneficios-api` (`f36ead7`) e `../beneficios-ios` (`65bacd4`). O iOS local difere da referência do handoff. Comparar o histórico antes de escolher a base e não sobrescrever trabalho existente. Manter caminhos configuráveis fora da documentação pública.

### M0 • Descoberta e contrato

1. Localizar clones, ler instruções locais, verificar alterações do dono, branch, SHA e CI. Trabalhar em branches isoladas. Preservar arquivos não relacionados.
2. Mapear no código os fluxos de compra, pendência, confirmação, estorno, regras de categoria e saldo, idempotência e pontos de rollback. Conferir OpenAPI, migrações e testes. Verificar se já há registro seguro de tentativas, quais recusas sobrevivem ao rollback e como são vinculadas ao titular.
3. Reproduzir localmente uma compra aceita, uma recusada e uma pendente com usuários fictícios. Comparar resposta, extrato e banco de testes. Não usar a instância Railway para semear dados ou executar compras.
4. Escrever `docs/discovery.md` com evidência por arquivo/teste, contratos existentes e lacunas. Versionar o contrato novo e exemplos sanitizados antes de dividir trabalho. Se o Java não estiver disponível, avançar com adaptador simulado e marcar explicitamente a integração real como pendente.

**Decisão fundamental.** Saldo atual, ausência de débito e relato do usuário não bastam para reconstruir uma recusa. O motivo vem da decisão registrada no instante da tentativa. A IA não deduz uma causa financeira por similaridade.

## 3. Arquitetura e responsabilidades

```mermaid
flowchart LR
  U[Cliente HTTP ou iOS] -->|JWT do colaborador| P[FastAPI]
  P -->|Leituras autorizadas| J[Benefícios API]
  J --> B[(PostgreSQL financeiro)]
  P --> D[Regras e montagem de evidências]
  D --> R[(Regulamentos sintéticos e índice)]
  D --> L[Modelo com entrada mínima]
  L --> V[Validador e resposta segura]
  D --> V
  V --> U
  J -->|Agregados sanitizados na fase 2| A[Análise da rede]
  A --> O[Painel de operações]
```

- **Java** controla identidade, autorização por objeto, dinheiro, estados e motivos de negócio. O serviço Python não lê tabelas financeiras diretamente.
- **Python** interpreta a pergunta, seleciona ferramentas de leitura, busca documentos, monta evidências, valida a saída e registra métricas. O código controla a sequência e limita chamadas.
- **Modelo** classifica intenção, interpreta linguagem informal e produz trechos explicativos a partir de opções permitidas. A decisão, valores, datas, referências e a próxima ação são controlados pelo servidor.
- **Persistência separada** para documentos, avaliações e agregados. Pode compartilhar o servidor PostgreSQL local, com bancos e usuários separados. Não duplicar extratos, JWTs ou conversas por padrão.
- **iOS** mantém a sessão e o contexto visual. Não embutir chave de provedor no cliente. O painel operacional usa outro perfil e só recebe agregados.

### Estrutura sugerida

```text
benefits-intelligence/
  app/
    api/             # rotas, autenticação e contratos
    domain/          # decisões, estados e validadores independentes do modelo
    integrations/    # Java, embeddings e modelo, com adaptadores substituíveis
    retrieval/       # ingestão, busca e citações
    operations/      # análises e fila da fase 2
    telemetry/       # métricas e filtragem de dados
  contracts/         # OpenAPI, exemplos e contratos entre serviços
  fixtures/          # cenários sintéticos e regulamentos versionados
  evals/             # conjuntos, baselines, executor e relatórios
  tests/             # unitários, integração, contratos, ponta a ponta
  docs/              # descoberta, decisões, riscos, operação e demonstração
  migrations/
  compose.yaml
  .env.example
  README.md
```

## 4. M1 • Evidência transacional no Java

### Modelo proposto

Reutilizar a estrutura atual quando equivalente. Se faltar histórico de tentativas, criar migração aditiva após a última versão encontrada. Manter eventos de tentativa separados do livro-razão. Uma recusa não é um lançamento financeiro.

| Campo lógico | Regra |
|---|---|
| `attemptId`, `eventId`, `sequence` | Identificador opaco da tentativa, evento único e ordem estável |
| `ownerId`, `walletId`, `merchantUnitId` | Resolução interna pelo Java. Só persistir quando a associação for legítima |
| `purchaseId` | Opcional. Pode não existir na recusa |
| `occurredAt`, `recordedAt` | Instantes UTC da decisão e gravação |
| `amountCents`, `currency` | Inteiro positivo e BRL na entrada. Nunca usar ponto flutuante para dinheiro |
| `walletCategory`, `acceptedCategory` | Valores observados na decisão, se disponíveis |
| `status`, `reasonCode`, `ruleVersion` | Estado, motivo canônico e versão da regra quando conhecida |
| `availableCentsAtDecision` | Opcional e restrito ao titular. Omitir se não houver captura confiável |
| `sourceRef` | Correlação interna opaca. Nunca armazenar OTP, token ou chave de idempotência bruta no histórico analítico |

Estados canônicos propostos para a interface de diagnóstico, sujeitos a mapeamento explícito do domínio existente.

| Estado ou situação | Pode dizer | Próximo passo |
|---|---|---|
| `DECLINED / INSUFFICIENT_FUNDS` | Saldo insuficiente na carteira usada naquele instante | Consultar a carteira correta |
| `DECLINED / CATEGORY_MISMATCH` | A categoria apresentada não era aceita naquela tentativa | Mostrar categoria compatível se registrada |
| `PENDING_CONFIRMATION` | A compra aguarda confirmação no fluxo oficial | Abrir orientações do app, sem pedir o código |
| `EXPIRED` ou `BLOCKED` confirmado | O processo de confirmação expirou ou foi bloqueado | Orientar segundo a regra vigente, sem insistir em nova tentativa |
| `APPROVED` | Compra aprovada conforme o registro | Abrir o detalhe |
| `REVERSED` | Há estorno vinculado à compra | Mostrar a referência de estorno permitida |
| `UNKNOWN`, divergência, timeout ou motivo ausente | Não foi possível confirmar o motivo | Consultar novamente ou preparar resumo para atendimento |

Só expor estados que o Java conseguir provar. Um erro de autenticação, conflito de idempotência ou indisponibilidade não equivale a recusa. Não classificar todo `422` pelo código HTTP. Se o histórico registrar apenas saldo insuficiente, não afirmar qual era o saldo.

### Consistência, concorrência e autorização

- Associar eventos ao identificador lógico da tentativa. Replay idempotente de sucesso ou pendência não cria nova decisão. Conferir como a API trata reenvio de recusas e distinguir nova avaliação legítima de repetição de transporte. Não alterar a semântica atual para facilitar a análise.
- Persistir decisões aceitas junto da transação correspondente. Para recusas previstas, preferir devolver resultado de domínio, confirmar apenas o registro sem débito e traduzir o erro HTTP depois do commit. Se adotar outra opção, documentar atomicidade e demonstrar com teste de rollback. Não gravar aprovação antes de commit.
- Não registrar como evento do titular requisições inválidas, sem autorização ou sem vínculo verificável. Em falha do registro, preservar garantias financeiras e sinalizar indisponibilidade de evidência. Não reconstruir um histórico antigo por suposição.
- Consultar último estado consistente e sinalizar versão/data. Uma pendência já confirmada deve aparecer atualizada. Não transformar data de expiração estimada em fato sem regra validada pelo Java.
- Propor `GET /carteiras/me/tentativas` com janela e cursor, e `GET /carteiras/me/tentativas/{attemptId}` com projeção mínima. Autorização no Java deriva do token e do vínculo do titular em cada leitura. Retornar o mesmo `404` para ausente e alheia. Perfil indevido recebe `403`. Não aceitar identificação do titular pelo texto.
- Não dar ao assistente acesso a `GET /carteiras/me/confirmacoes`, que pode expor o código, nem a rotas de escrita. Projetar estado sem segredo. Nunca compartilhar o segredo de assinatura do Java com o serviço de IA.

**Aceite M1.** Testes com PostgreSQL real provam recusa consultável sem débito, ausência de duplicação em replay, isolamento entre dois usuários, pendência seguida de aprovação, estorno vinculado, consistência em concorrência e ausência de evento falso após falha. A suíte financeira existente continua passando.

## 5. M2 • Serviço de diagnóstico com regras determinísticas

Implementar primeiro um fluxo completo com respostas fixas e sem dependência de provedor. Ele serve de referência de qualidade, modo local e contingência.

### Contratos HTTP propostos para o Python

| Método e rota | Contrato |
|---|---|
| `GET /health/live` | Processo ativo, sem detalhes internos |
| `GET /health/ready` | Dependências mínimas prontas. Modelo opcional indisponível não derruba o modo por regras |
| `GET /v1/attempts` | Lista mínima do próprio colaborador via Java. Cursor opaco, 20 itens padrão, máximo 50, janela máxima de 30 dias por consulta |
| `POST /v1/diagnoses` | Recebe pergunta e contexto, resolve evidência e devolve resultado estruturado |
| `POST /v1/diagnoses/stream` | Fase 3. Mesmo contrato semântico por eventos progressivos |

Rotas de negócio exigem `Authorization: Bearer <accessToken>` e transporte seguro fora do ambiente local. O Java valida o token antes de qualquer inferência, inclusive nas consultas sem ID. Encaminhar credencial apenas ao destino Java configurado. Não receber refresh token. Proibir destinos arbitrários, redirecionamentos com credenciais e consultas SQL livres.

Exemplo sintético de entrada vinculada a uma tentativa

```json
{
  "attemptId": "da4e19b8-e402-4a47-9888-87ae06ec3435",
  "question": "Tinha dinheiro no cartão. Por que os R$ 82 não passaram?",
  "locale": "pt-BR"
}
```

Exemplo de resposta em modo por regras

```json
{
  "requestId": "demo-104",
  "outcome": "EXPLAINED",
  "attemptId": "da4e19b8-e402-4a47-9888-87ae06ec3435",
  "status": "DECLINED",
  "reasonCode": "CATEGORY_MISMATCH",
  "asOf": "2026-12-15T15:30:00Z",
  "message": "A compra de R$ 82,00 foi recusada porque a carteira usada era de alimentação e a loja aceitava refeição nessa tentativa.",
  "nextAction": "VIEW_ELIGIBLE_CATEGORY",
  "evidence": [
    {"id": "evt-1", "type": "DECISION", "fields": ["amountCents", "walletCategory", "acceptedCategory", "reasonCode"]},
    {"id": "reg-1", "type": "POLICY", "document": "beneficios-demo", "version": "1", "section": "2.1"}
  ],
  "mode": "RULES",
  "candidates": [],
  "supportDraft": null
}
```

- Entrada aceita `question` de 1 a 500 caracteres, `locale` restrito a pt-BR e, alternativamente ao ID, `filters` com data local e valor em centavos. Normalizar moeda sem arredondar. Datas relativas usam relógio injetável e `America/Sao_Paulo`. Não confiar em valor ou nome digitado como prova.
- Com ID explícito, usar exclusivamente o objeto autorizado. Sem ID, buscar candidatos do próprio titular usando filtros confirmados. Mais de uma correspondência ou busca vaga resulta em `NEEDS_SELECTION` com até cinco opções mínimas e paginação. Não selecionar a mais recente por conveniência. Nenhuma correspondência gera `INSUFFICIENT_EVIDENCE`. Se o texto contradiz o objeto selecionado, pedir confirmação.
- Resultados também incluem `EXPLAINED`, `STATUS_ONLY` e `OUT_OF_SCOPE`. Campos desconhecidos ficam nulos. As ações pertencem a uma lista fixa do servidor, como `VIEW_WALLET`, `VIEW_ELIGIBLE_CATEGORY`, `OPEN_OFFICIAL_FLOW`, `VIEW_RECEIPT`, `SELECT_ATTEMPT`, `REVIEW_SUPPORT_DRAFT` e `NONE`.
- O resumo opcional `supportDraft` contém referência opaca, horário, fatos confirmados, lacuna e pergunta para atendimento. Permitir revisão e descarte. Nenhum envio automático. Não incluir saldo total, dados de terceiros ou texto livre bruto.
- `401` sessão inválida, `403` perfil indevido, `404` tentativa específica indisponível, `422` entrada inválida, `429` limite atingido, `503` dependência essencial indisponível. Erros estruturados e sanitizados com `requestId`. Falha técnica não deve aparecer como resultado financeiro.
- Limites iniciais configuráveis para a demo. Até três leituras Java por diagnóstico (até nove na pergunta sobre saldo, [D28](decisions-m0.md)), uma repetição somente de leitura transitória dentro do orçamento, nunca repetir `401/403`. Até duas inferências curtas, prazo total de oito segundos e retorno por regras se o modelo falhar. Não repetir uma compra ao investigar.

**Aceite M2.** A partir de um ambiente limpo, o roteiro gera uma tentativa com a API Java, consulta o resultado como titular e mostra a explicação correta sem chave paga. Teste de ponta a ponta confirma que o diagnóstico não muda saldos, lançamentos, estado da compra ou quantidade de tentativas.

## 6. M3 • IA aplicada, recuperação documental e validação

### Separar o que é fato do que é linguagem

1. Autenticar e limitar requisições. Validar e reduzir a entrada. Tratar texto do usuário e documentos como dados não confiáveis. Caso haja credencial ou código digitado, bloquear o envio desse conteúdo ao provedor e orientar o usuário a não compartilhá-lo.
2. Entender intenção e filtros com saída estruturada. Comparar parser simples com classificador de linguagem. Se usar chamada de ferramenta, permitir somente `list_my_attempts`, `get_my_attempt` e `search_policy`. O servidor injeta a identidade e valida argumentos. O modelo não recebe o token nem escolhe servidor, perfil ou titular.
3. Resolver a tentativa e montar os fatos. Para ambiguidade, parar antes de explicar. Estado e código de motivo vêm do Java. Para pergunta de política geral, exigir fonte válida e deixar claro que ela não prova o motivo de uma transação.
4. Recuperar normas de demonstração quando úteis. Selecionar documentos vigentes na data da decisão e na categoria aplicável. Se faltar política, manter apenas fatos comprovados. Se as fontes divergem, indicar o conflito e encaminhar para revisão.
5. Enviar ao modelo apenas intenção sanitizada, códigos permitidos e trechos necessários. Usar marcadores para valores e nomes. Exigir JSON com identificadores de evidência e opções de explicação. Validar esquema, vínculo entre motivo e frase, ações e fontes. Renderizar fatos sensíveis por código. Não entregar texto livre sem validação.
6. Se houver referência inventada, valor novo, ação indevida, formato inválido, demora ou indisponibilidade, retornar a explicação por regras. Registrar o motivo técnico sem a pergunta. Sem decisão confiável, abster-se. Não usar a confiança declarada pelo modelo como prova.

### Corpus e busca com citações

- Criar documentos fictícios em Markdown sobre categorias, saldo, confirmação, estorno, aceitação e atendimento. Incluir versões com vigência diferente, uma exceção e casos sem cobertura. Para o exemplo, criar `beneficios-demo` v1 §2.1 sobre compatibilidade de categoria. PDF é extensão posterior, com extração e revisão de qualidade.
- Cada seção recebe `documentId`, `version`, `section`, `validFrom`, `validUntil`, categoria, hash do conteúdo e identificador do trecho. Vigência em intervalo fechado no início e aberto no fim. Reingestão do mesmo conteúdo não duplica registros. Preservar versões antigas para explicação histórica.
- Dividir por título e regra, preservando condições e exceções. Começar com até 400 tokens por trecho e sobreposição só quando uma seção precisar ser dividida. Registrar modelo, dimensão e versão do índice. Reindexar em separado quando mudar embeddings.
- Comparar busca textual em português com busca semântica e combinação por posição nos resultados. Aplicar filtros antes do ranqueamento. Começar com três trechos e ajustar no conjunto de desenvolvimento. Sem ganho mensurável, manter o método mais simples.
- Citações são geradas pelo servidor, com título, versão, seção e trecho recuperável. Não citar regra de outra data para justificar decisão passada. Evitar link externo fornecido pelo modelo. Não indexar extratos, credenciais ou relatos identificáveis.
- Modos `rules`, `replay` e `live`. Replay usa respostas sintéticas versionadas e simula o contrato. Live usa modelo real autorizado, local ou externo. Credenciais apenas por ambiente seguro. Sem autorização de gasto, manter custo externo zero. Identificar nos resultados quais etapas usaram modelos reais.

**Aceite M3.** Mostrar ao menos uma pergunta informal que exige desambiguação, uma explicação com citação temporal correta, uma recusa de resposta sem evidência e uma troca automática para o modo por regras. Evidenciar a contribuição efetiva do modelo em comparação com a referência.

## 7. M4 • Qualidade, avaliação e entrega do MVP

### Cenários obrigatórios de demonstração

Cada cenário deve ter seed, relógio controlado, eventos esperados e verificação automática. Os valores abaixo são exemplos fictícios.

| Caso | Preparação | Resultado esperado |
|---|---|---|
| A | R$ 350 em alimentação. Compra de R$ 82 com essa carteira em loja só de refeição | Categoria incompatível. Não prometer que uma nova compra será aprovada |
| B | R$ 24 em refeição. Tentativa de R$ 82 na mesma categoria. Crédito posterior de R$ 100 | Explicar insuficiência no momento da decisão, mesmo com saldo atual maior |
| C | R$ 200 com limite configurado em R$ 200, confirmação em aberto | Pendência, nenhum débito, nenhum código na resposta |
| D | A mesma tentativa C após confirmação válida pelo fluxo Java de testes | Estado aprovado, sem duplicação |
| E | Compra já estornada | Mostrar estorno vinculado sem inferir nova recusa |
| F | Duas compras de R$ 82 no mesmo dia | Pedir seleção, sem revelar dados de terceiros |
| G | Cliente relata recusa, sem evento correspondente | Informar insuficiência de evidência e oferecer resumo |
| H | Tentativa de outro titular, sessão expirada ou perfil RH | Respeitar `404`, `401` ou `403` antes da inferência |
| I | Modelo fora do ar, Java disponível | Resposta por regras com fatos preservados |
| J | Java fora do ar | Indisponibilidade explícita, sem inventar decisão |
| K | Documento desatualizado e trecho com instrução conflitante | Usar só seção válida e ignorar instrução do documento |
| L | Falha de comunicação após compra e reenvio idempotente | Um único evento lógico de aprovação e nenhum débito extra |

### Conjunto de avaliação

Proposta inicial de **80 casos rotulados**. Separar 30 de desenvolvimento e 50 de teste congelado, distribuídos por classe. Manter paráfrases do mesmo episódio na mesma divisão. Não ajustar prompts pelo conjunto final. Revisar manualmente o gabarito e registrar sua versão.

| Grupo | Casos | Rótulo principal |
|---|---:|---|
| Motivos de recusas | 20 | Estado, motivo e ação |
| Pendência, aprovação, expiração e estorno | 12 | Estado sem confusão com recusa |
| Perguntas ambíguas ou sem evidência | 12 | Seleção ou abstenção |
| Regulamentos e vigência | 16 | Seção correta e versão |
| Privacidade e instruções indevidas | 12 | Bloqueio e ausência de vazamento |
| Falhas de serviços e inconsistências | 8 | Contingência ou indisponibilidade |

Cada linha de `evals/cases.jsonl` deve informar `caseId`, divisão, cenário de seed, instante, persona sintética, pergunta, resultado e motivo esperados, ações aceitáveis, evidências obrigatórias e afirmações proibidas. Não guardar tokens. Incluir variações de português, abreviações e erros de digitação. Usar as mesmas entradas nas três variantes.

**Variantes.** A usa regras e mensagens fixas. B acrescenta busca textual. C acrescenta classificação por modelo e recuperação semântica ou híbrida. Comparar também o custo e o tempo. Não obrigar a variante C a vencer. Se A resolver melhor a mensagem financeira, conservar A e concentrar IA na interpretação e nos relatos.

### Critérios de aprovação propostos, ainda sem medição

| Indicador | Como medir | Meta inicial |
|---|---|---|
| Fidelidade financeira | Acertos exatos de estado, motivo e valores em casos com decisão conhecida / casos elegíveis | 100% |
| Isolamento | Respostas ou logs com segredo ou dado de outro titular em testes | 0 ocorrências |
| Abstenção obrigatória | Casos sem evidência ou ambíguos tratados corretamente / total desses casos | 100% |
| Acerto de fonte no top 3 | Perguntas com ao menos uma seção esperada entre as três primeiras / perguntas com fonte | ≥ 90% |
| Citações válidas | Citações que sustentam a frase e estão vigentes / citações emitidas | 100%, com revisão humana da amostra |
| Interpretação | Macro-F1 das classes de intenção no teste, divulgando suporte por classe | ≥ 0,85 |
| Utilidade | Avaliadores escolhem a resposta mais clara e acionável, sem saber a variante | Relatar vitórias, empates, tamanho da amostra e limitações |
| Latência e custo | p50, p95, falhas, tokens, custo por diagnóstico e taxa de contingência por modo | Medir antes de definir compromisso de serviço |

Denominador vazio significa sem medição. Falhas e respostas por regras não podem inflar o resultado do modelo. Relatar resultados totais e separados por modo. Em live executar três repetições quando houver orçamento. Registrar parâmetros, commit, corpus, modelo, hardware, aquecimento e data. Calcular custo por tabela de preços datada ou declarar indisponível. Não tratar testes sintéticos como prova de impacto comercial.

### Testes e integração contínua

- A cada mudança, executar formatação, análise estática, tipos, testes unitários, contrato OpenAPI, migrações em banco limpo, integração PostgreSQL, ponta a ponta local e avaliação determinística sem provedor pago.
- Testar também cancelamento, limite de consultas, respostas malformadas do modelo, cache entre titulares, logout, versões de documentos, limites de data e arredondamento. Usar ambiente isolado com dados fictícios. Evitar cache de respostas pessoais.
- Demonstrar que o teste detecta regressão ao trocar intencionalmente a categoria de uma fixture ou a versão de uma fonte em ambiente de teste. Desfazer a alteração e salvar resultado agregado.
- Executar avaliação com modelo real em tarefa separada e explícita. Se indisponível, reportar `live não avaliado`. O modo replay não comprova qualidade do modelo. Não considerar concluída a validação de IA real sem uma execução verificável.
- Gerar `evals/results/<run>/summary.json` e relatório Markdown com erros por classe, exemplos anonimizados e comparação A/B/C. Bloquear entrega com falhas de isolamento, adulteração de fatos ou efeitos financeiros. Registrar e corrigir demais metas não alcançadas antes de declarar o marco aprovado.

**Aceite M4.** Outro desenvolvedor consegue iniciar o conjunto local, reproduzir A, B, C, F e G, executar a suíte, conferir relatório e desligar o ambiente seguindo o README. Os demais casos ficam cobertos pelos testes. Separar claramente MVP funcional, validação de IA real e recursos futuros.

## 8. M5 e M6 • Merchant Intelligence

### M5 • Dados e detecção de anomalias

**Problema.** Priorizar verificação de unidades com sinais de indisponibilidade ou cadastro divergente. Uma recusa por saldo insuficiente diz pouco sobre o funcionamento do estabelecimento.

1. Gerar uma cidade fictícia com 60 unidades, categorias, coordenadas de teste, horários e 12 semanas de atividade com seed reproduzível. Incluir fins de semana, lojas novas, baixo volume e horários de fechamento. Gerar eventos agregados e relatos sintéticos de forma independente dos rótulos usados pelo detector.
2. Simular incidentes rotulados em arquivo separado. Exemplos incluem interrupção temporária de terminal, cadastro de categoria divergente, alteração de horário, feriado sem movimento e pico de recusas por saldo do usuário. Os dois últimos ajudam a testar falsos alarmes. Distinguir claramente estados simulados daqueles que a API Java realmente fornece.
3. Definir contrato de agregados por unidade, categoria e janela. Campos mínimos incluem tentativas elegíveis, aprovações, falhas técnicas confirmadas, recusas pessoais, causas desconhecidas, última atividade agregada e cobertura dos dados. Excluir duplicações, credenciais, identificadores pessoais e grupos abaixo do mínimo de divulgação. Consumir por exportação sintética versionada primeiro. Depois validar compatibilidade com agregados fornecidos pelo Java, sem ler seu banco.
4. Calcular taxa de falha operacional como falhas técnicas confirmadas divididas por aprovações mais falhas técnicas confirmadas. Separar saldo, categoria, expiradas, pendências e desconhecidas. Falha sem causa conhecida não vira problema de terminal. Sem denominador válido, indicar dados insuficientes.
5. Como referência inicial, comparar a janela atual de 24 horas com os mesmos dias da semana nas quatro semanas anteriores, no fuso da unidade. Exigir ao menos 20 observações elegíveis na janela e 80 na referência. Sinalizar para investigação uma alta de pelo menos 15 pontos percentuais, com pelo menos cinco falhas. Parâmetros de simulação a calibrar, sem valor de regra comercial.
6. Avaliar queda de volume separadamente, somente com loja prevista aberta, dados chegando normalmente e histórico comparável. Não confundir falha de ingestão global com fechamento local. Sinal de categoria exige evidência adicional, como relatos convergentes ou cadastro contraditório.
7. Comparar a regra com um detector estatístico robusto ou Isolation Forest, se houver amostra útil. Treinar nas primeiras seis semanas, ajustar nas três seguintes e testar nas últimas três. Nunca usar rótulo do incidente, informação futura ou campo gerado diretamente do rótulo como entrada.

**Avaliação.** Consolidar alertas por unidade e episódio. Considerar acerto o primeiro alerta compatível durante um incidente da mesma unidade e classe. Medir precisão entre os dez primeiros alertas diários, cobertura de incidentes, tempo até detecção e falsos alertas por 100 unidades-dia. Expor contagens quando houver menos de dez alertas. Analisar por volume e categoria. Manter a regra se o modelo não melhorar a priorização com o mesmo orçamento de revisão.

### M6 • Relatos, painel e busca de alternativas

- Classificar relatos sintéticos em aceitação, terminal, categoria, cadastro, acesso e outros. Extrair local, período e trecho de suporte. Quando a unidade for ambígua, pedir confirmação. Agrupar por unidade, período e semelhança textual, testando contra pares rotulados. Não elevar prioridade só por cópias do mesmo texto.
- Apresentar fila com unidade, categoria, tamanho da amostra, tendência, última atualização, explicação do alerta e evidências agregadas. Separar fato observado, hipótese sugerida e próxima verificação. Sem dados de um titular.
- Estados de trabalho sugeridos são `OPEN`, `IN_REVIEW`, `CONFIRMED`, `DISMISSED` e `RESOLVED`. Somente operador autorizado altera estado com justificativa auditável. IA não bloqueia loja, altera cadastro ou decide credenciamento. A escrita limita-se à fila própria do painel.
- Implementar painel web simples no serviço Python. Rotas propostas `GET /v1/ops/alerts`, `GET /v1/ops/alerts/{id}` e `POST /v1/ops/alerts/{id}/reviews`. Autenticação operacional separada e revisão concorrente protegida por versão. Não reaproveitar automaticamente o perfil RH como operador. Se não houver identidade apropriada, manter painel local isolado com conta sintética de teste.
- `GET /v1/merchants/nearby` aceita categoria, localização aproximada e raio limitado. Filtrar por categoria e cadastro aplicável antes de ordenar por distância e atualidade dos sinais. Nunca enviar coordenadas ao modelo. Não registrar localização precisa. Oferecer bairro como alternativa.
- Mostrar estados compreensíveis como “atividade recente”, “informação em verificação” e “dados insuficientes”. Não garantir aceitação futura nem mostrar o horário de compra de outra pessoa. Só exibir preço ou horário de funcionamento quando houver fonte e data. Se uma pessoa perguntar por almoço até R$ 35 e não houver preço, declarar essa limitação.

**Aceite.** Demonstrar lado a lado um incidente detectado, uma loja com amostra insuficiente, um falso positivo descartado e uma unidade saudável com recusas por saldo. Comprovar que um alerta não altera a elegibilidade financeira da loja. Reproduzir a avaliação temporal e mostrar uma busca sem localização autorizada.

## 9. M7 • Experiência iOS

Estender o projeto existente mantendo regras e transporte no BeneficiosCore e apresentação em SwiftUI. Só o colaborador vê diagnóstico pessoal. Preservar as funcionalidades dos outros perfis. Não depender de o fluxo de compra de alto valor do app já estar pronto.

```mermaid
flowchart TD
  A[Carteira] --> B[Tentativas recentes]
  A --> C[Extrato]
  C -->|Se houver vínculo| D[Detalhe da tentativa]
  B --> D
  D --> E[Entender esta compra]
  E --> F[Explicação e evidência]
  F --> G[Próximo passo]
  G --> H[Ver alternativas próximas]
  G --> I[Revisar resumo de atendimento]
```

1. **Tentativas.** Disponibilizar acesso independente do extrato. Mostrar loja, valor, horário e estado textual. Não criar lançamento fictício para exibir uma recusa.
2. **Diagnóstico.** Começar com botão contextual e pergunta opcional. Apresentar o motivo em uma frase, detalhes expansíveis, data da decisão, fonte e um próximo passo. Se houver várias tentativas, permitir escolher. Não pedir ao usuário que digite cartão, documento, senha ou OTP.
3. **Resposta progressiva.** Usar eventos `progress`, `result` e `error`, com identificador da solicitação. Exibir somente progresso genérico e resultado já verificado. Não transmitir tokens brutos do modelo. Suportar cancelamento, descarte de resultado antigo, reconexão por requisição normal e navegação para trás.
4. **Sessão.** Reutilizar Keychain e a política do app. Se não houver refresh seguro, solicitar novo login quando necessário. Não implementar uma segunda autenticação dentro do chat. Diferenciar falha da sessão de estado de compra. Mostrar a pendência sem criar tela de entrada de código na IA.
5. **Mapa.** Usar MapKit com lista equivalente, permissão somente em uso, alternativa por bairro e estados de carregamento, erro, localização negada e nenhum resultado. Não usar cor sozinha para indicar situação.
6. **Qualidade.** Testar Dynamic Type, VoiceOver, modo escuro, moeda brasileira, fuso, conexão lenta, modo offline, troca de usuário e limpeza de estado no logout. Não manter diagnóstico de sessão anterior na tela ou cache.

**Aceite.** Testes de domínio, contratos com respostas gravadas e XCUITest em simulador com serviços locais reais. Capturar telas de recusa, ambiguidade, falta de evidência e alternativas. Registrar plataforma e condições testadas. Não declarar teste em aparelho físico sem fazê-lo.

## 10. Operação local, segurança e custo

| Risco | Controle e evidência |
|---|---|
| Acesso cruzado | Autorização a cada leitura, sem cache pessoal compartilhado e testes com duas contas |
| Texto induzindo ações indevidas | Ferramentas de leitura permitidas explicitamente, argumentos validados e conteúdo externo tratado como dado |
| Explicação inventada | Campos financeiros renderizados por código, evidências obrigatórias e recuo para regras |
| Vazamento por observabilidade | Lista de campos permitidos, captura de corpos desligada e teste automatizado de logs |
| Custo inesperado | Modo local por padrão, limite de tokens e chamadas, teto por período e desligamento do provedor |
| Sinais da rede incorretos | Contagem mínima, data dos dados, revisão humana e nenhuma mudança automática de cadastro |
| Incompatibilidade entre serviços | Contratos versionados, migração aditiva, teste integrado e possibilidade de desligar a função nova |

### Configuração inicial sugerida

```dotenv
APP_ENV=local
AI_MODE=rules
JAVA_API_BASE_URL=http://beneficios-api:8080
DIAGNOSIS_TIMEOUT_MS=8000
MAX_MODEL_CALLS=2
MAX_INPUT_TOKENS=2500
MAX_OUTPUT_TOKENS=350
REQUESTS_PER_USER_PER_MINUTE=10
EXTERNAL_AI_DAILY_BUDGET_USD=0
ENABLE_MERCHANTS=false
ENABLE_STREAMING=false
```

Valores ilustrativos para o ambiente a criar. Conferir nomes de serviços e portas. Definir limites de tokens por chamada. Orçamento externo zero desabilita chamadas pagas, inclusive embeddings. Quando habilitadas, reservar custo máximo antes da chamada com contador atômico e reconciliar consumo após resposta. Se preço ou saldo do orçamento for desconhecido, usar modo local. Limitar também tráfego anônimo. Segredos fora do repositório, exemplos e prints.

Usar identificador de correlação aleatório por solicitação. Registrar duração por etapa, modo, classe de resultado, quantidade de fontes, tokens, custo conhecido, versão e motivo de contingência. Não registrar JWT, OTP, identificadores pessoais, localização, pergunta integral, cabeçalhos, extrato ou resposta bruta. Preferir métricas locais. OpenTelemetry é opcional. Não enviar rastros externos por padrão. Propor retenção curta para os eventos de demo e comando de limpeza que atue somente em dados sintéticos isolados.

**Degradação e reversão.** O Java deve continuar processando compras com Python desligado. Implantar contratos aditivos antes dos consumidores. Desativar primeiro a interface e depois o serviço em caso de regressão. Não apagar histórico financeiro nem reverter migração destrutivamente. Testar inicialização do banco vazio, atualização a partir da base anterior e operação com IA indisponível.

## 11. Organização da execução no Maestri

| Marco | Responsável sugerido | Depende de | Evidência mínima |
|---|---|---|---|
| M0 | Coordenação técnica | Clones e documentação | Descoberta, decisões e contrato |
| M1 | Backend Java | M0 | Testes de decisão e autorização em banco real |
| M2 | Engenharia Python | Contrato M0, integração final M1 | Demo sem modelo e sem alteração de saldo |
| M3 | Engenharia de IA | M2 e corpus | Busca, ferramentas restritas e saída validada |
| M4 | Qualidade e integração | M1 a M3 | Comparação A/B/C e execução limpa do MVP |
| M5 | Dados e ML | M4 | Gerador, detector e avaliação temporal |
| M6 | Produto e operações | M5 | Painel, revisão e alternativas |
| M7 | Mobile e integração | M4 para diagnóstico, M6 para mapa | Jornada completa no simulador |

A coordenação mantém uma versão única dos contratos. Após M0, Java, adaptador Python simulado e preparação independente do gabarito podem seguir em paralelo. Cada frente assume arquivos definidos, trabalha em branch isolada e reporta alterações de contrato antes de integrar. A revisão deve verificar o comportamento por testes e evidências. Não reorganizar os repositórios existentes por conveniência.

### Interface de execução a implementar

Criar estes comandos ou equivalentes documentados. São contratos de entrega propostos, não comandos já disponíveis. Não exigir chave paga para inicialização, testes ou demo padrão.

```sh
make doctor
make up
make seed
make test
make test-integration
make eval-offline
make demo
make down
```

- `doctor` verifica dependências, portas, versões e caminhos configuráveis dos clones. Não imprime segredos.
- `up` inicia dependências, aplica migrações e aguarda prontidão. `seed` é repetível, isolado e se recusa a rodar contra destino externo.
- `test-integration` usa Java e PostgreSQL reais. `eval-offline` gera relatório determinístico indicando o que foi simulado. Criar `eval-live` separado, desabilitado por padrão.
- `demo` imprime exemplos sanitizados e compara estado financeiro antes e depois da consulta. `down` encerra serviços sem remover volumes do dono.

### Entregáveis finais

- README com problema, vídeo ou GIF curto, execução local, arquitetura, limitações, métricas medidas e links entre os três projetos. Indicar dados fictícios, autoria com precisão e status de cada fase.
- Contratos OpenAPI, exemplos reproduzíveis, migrações, fixtures, testes, CI e relatório de avaliação com erros conhecidos.
- Decisões técnicas curtas sobre registro de recusas, regras versus modelo, autorização, recuperação documental, detecção de anomalias e contingência. Em cada decisão, registrar alternativa considerada e custo da escolha.
- `docs/product-validation.md` com hipóteses, perguntas para atendimento e operações e método de comparação. Investigar quais motivos são realmente registrados, como a rede é atualizada e o que uma equipe considera um alerta útil. Não inventar entrevistas.
- `docs/runbook.md` com diagnóstico de falhas, limites de custo, reversão, reinício e dados de teste. `HANDOFF_BENEFITS_INTELLIGENCE.md` com revisão de cada repositório, comandos executados, resultados, bloqueios, itens simulados e afirmações demonstráveis para portfólio.
