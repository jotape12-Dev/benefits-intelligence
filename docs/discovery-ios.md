# Discovery iOS — `beneficios-ios` (M0 / Preparação para M7)

- **Data da inspeção:** 2026-12-15
- **Escopo:** Inspeção estritamente *read-only* do clone local `../beneficios-ios` para subsidiar M0 e registrar pré-requisitos/lacunas para M7 (`docs/SPEC.md` §2 e §9).
- **Nota metodológica:** Fatos verificados no código/comandos, hipóteses e limitações estão separados explicitamente. Nenhuma alteração foi feita no repositório `beneficios-ios`.

---

## 1. Estado do repositório, branch, SHA e divergência da SPEC

### Fatos verificados

- **Caminho inspecionado:** `../beneficios-ios`
- **Branch atual:** `main` acompanhando `origin/main`, árvore limpa (`git status -sb` → `## main...origin/main`).
- **HEAD atual:** `65bacd41ace7d21e252c51da7f70dd02fd670a72` (`65bacd4` — `docs: secao Demonstracao publica da API e como apontar o app`).
- **Divergência em relação à `docs/SPEC.md` §2:** a referência `19bb8e2` citada na SPEC **não existe no clone local**:
  - Comando: `git cat-file -t 19bb8e2`
  - Resultado real: `fatal: Not a valid object name 19bb8e2`
- **Ação adotada:** conforme `docs/SPEC.md` §2, nenhum `reset` ou alteração de histórico foi feito; esta descoberta toma `65bacd4` como base real verificada.

### Instruções locais e configuração

- `README.md`: documenta arquitetura, decisões técnicas (`Money`, `Session`, `URLSessionConfiguration.ephemeral`, `ProblemDetail`, idempotência, ATS), execução local (`xcodegen generate` + `xcodebuild test`), demonstração pública e limites honestos.
- `docs/UI.md`: documenta fluxo das telas, estados, política de sessão (`purgePending` em `UserDefaults`), textos de erro em pt-BR e `accessibilityIdentifier`s preparados para `XCUITest`.
- `Package.swift`: `swift-tools-version: 5.10`, plataformas `.iOS(.v17)` e `.macOS(.v14)`, zero dependências externas, targets `BeneficiosCore` e `BeneficiosCoreTests`.
- `project.yml` (XcodeGen): deployment target iOS `17.0`, `xcodeVersion: "26.6"`, `SWIFT_VERSION: "5.0"`, targets `BeneficiosApp`, `AppTests` e `BeneficiosCoreTests` (sem target de `XCUITest` ainda).
- `Config/Debug.xcconfig` e `Config/Release.xcconfig`: `API_BASE_URL` injetada no `Info.plist`; ATS permite rede local somente em Debug (`Info-Debug.plist`) e exige HTTPS em Release (`Info-Release.plist`), verificado por `scripts/check-ats.sh`.
- Não há `AGENTS.md` nem `CLAUDE.md` na raiz do clone `beneficios-ios`.

### CI (`.github/workflows/ci.yml` e `scripts/ci-test.sh`)

- Workflow `iOS CI` dispara em `push` para `main` e `pull_request`.
- Runner fixado em `macos-26` com Xcode `26.6`, timeout de 30 min.
- Passos:
  1. Seleciona `/Applications/Xcode_26.6.app/Contents/Developer`.
  2. Executa `scripts/check-ats.sh`.
  3. Instala `XcodeGen 2.49.1` validando SHA-256 fixo (`85a9fc411a8d0c1679093b9cd56f6cc4d6b360758eb8a0819cc730e10730f63b`).
  4. Roda `xcodegen generate`.
  5. Roda `scripts/ci-test.sh` (seleciona dinamicamente um simulador iPhone do runtime iOS mais novo por UDID, faz boot explícito, roda `xcodebuild test` no scheme `BeneficiosApp` com 1 repetição se ocorrer "Unable to find a device").
  6. Publica `xcodebuild.log` e `Test.xcresult` como artefatos.

---

## 2. Estrutura do `BeneficiosCore` e da camada `App/`

### `Sources/BeneficiosCore/` (módulo SwiftPM sem dependências externas)

| Arquivo | Responsabilidade verificada |
|---|---|
| `BeneficiosAPI.swift` | Protocolo `BeneficiosAPI: Sendable` com 6 operações: `login`, `balances`, `statement(page:size:)`, `credit`, `purchase(carteiraId:valorCentavos:idempotencyKey:)`, `reverse(compraId:)`. |
| `URLSessionBeneficiosAPI.swift` | Implementação HTTP real sobre `URLSessionConfiguration.ephemeral` (sem cache em disco, sem cookies, timeouts 30 s/60 s). Exige HTTPS fora de `DEBUG`. Mapeia `ProblemDetail` em `APIError` sanitizando `detail` (sem caracteres de controle, máx. 200 chars). |
| `MockBeneficiosAPI.swift` | Dublê de testes e `#Preview` baseado em filas de resultados (não armazena senha). |
| `Models.swift` | `Perfil` (`RH`, `COLABORADOR`, `ESTABELECIMENTO`), `Session` (redige `accessToken` em `description`/`debugDescription`, `isExpired(at:margin:)` com margem padrão 30 s), `WalletBalance` (`saldoCentavos: Int64`), `EntryType` (`CREDITO`, `DEBITO`, `ESTORNO`), `StatementEntry`, `StatementPage`, `CreditReceipt`, `PurchaseReceipt`, `ReversalReceipt`, `ProblemDetail`. |
| `APIError.swift` | Enum `APIError`: `invalidCredentials`, `sessionExpired`, `forbidden`, `notFound`, `validation`, `unprocessable`, `conflict`, `lockTimeout`, `network`, `server(Int)`, `decoding`. |
| `PurchaseAttempt.swift` | Gerencia `Idempotency-Key` (UUID minúsculo) por tentativa de compra, reentrância (`alreadyInFlight`), reutilização em erros incertos (`503`, rede, `5xx`, `decoding`), reset em `2xx`/erro definitivo/mudança de pedido, e descarte por geração (`superseded`) em logout/401. |
| `SessionStore.swift` | Protocolo `SessionStore` + `InMemorySessionStore` + `KeychainSessionStore` (`kSecAttrAccessibleWhenUnlockedThisDeviceOnly`, remove item corrompido automaticamente). |
| `JWTDecoder.swift` | Decodifica payload base64url do JWT sem validar assinatura, apenas para rotear `perfil` e `uid` na UI. |
| `Money.swift` | Dinheiro exclusivamente em `Int64` (centavos), parser estrito e formatação manual em `R$` sem `Locale`/`NumberFormatter`. |
| `ISO8601Date.swift` | Decoder de datas ISO-8601 aceitando 0 a 9 dígitos fracionários. |
| `APIConfiguration.swift` | Lê e valida `API_BASE_URL` do `Info.plist` (HTTPS obrigatório fora de Debug). |

### `App/` (SwiftUI + `@Observable`, sem lógica de rede nas Views)

- `AppViewModel`: restauração de sessão, expiração com margem de 30 s, guarda contra 401 de sessão anterior (`handleSessionExpired(from:)` por `userId` + `accessToken`), marca persistente `session.purgePending` em `UserDefaults` caso `KeychainSessionStore.clear()` falhe.
- `CollaboratorViewModel` / `CollaboratorView`: exibe saldos por carteira (`ALIMENTACAO`/`REFEICAO`), cópia de `carteiraId` em minúsculas e extrato paginado com guarda de geração contra respostas obsoletas. **Ainda não possui seção de tentativas recentes, tela de diagnóstico nem mapa.**
- `MerchantViewModel` / `MerchantView`: compra com `PurchaseAttempt`, histórico somente em memória da sessão e estorno com alerta de confirmação.
- `HRViewModel` / `HRView`: crédito em carteira.
- `ErrorMessageMapper`: traduz `APIError` para mensagens em pt-BR por contexto (`login`, `general`, `purchase`, `reversal`).

---

## 3. Verificação específica: `202`, renovação de sessão e erros de OTP

Verificado diretamente no código (`Sources/`, `App/`, `Tests/`, `AppTests/`) e confirmado por busca lexical (`grep -rnEi "202|refresh|otp|confirmac|pendente|pending"`):

| Item da SPEC §2 | Estado real em `65bacd4` | Evidência no código | Impacto para M7 |
|---|---|---|---|
| **Tratamento de `202` (compra pendente)** | **Ausente.** | `URLSessionBeneficiosAPI.swift` (L121-128) aceita qualquer `200..<300` e tenta decodificar `PurchaseReceipt` (`lancamentoId`, `carteiraId`, `valorCentavos`, `criadoEm`). Se a API Java retornar `202` com payload de pendência sem `lancamentoId`, o cliente atual lança `APIError.decoding` (que `PurchaseAttempt` trata como erro incerto). Não há tipo de resposta pendente nem rota de confirmações. | Para M7 (diagnóstico do Colaborador), a SPEC §9 explicita que não se deve depender de o fluxo de compra de alto valor estar pronto; porém o cliente de diagnóstico precisará exibir o estado `PENDING_CONFIRMATION` (e orientar abrir fluxo oficial sem pedir OTP). |
| **Renovação automática de sessão (refresh)** | **Ausente.** | `Session` (`Models.swift` L9-31) guarda apenas `accessToken`, `expiresAt`, `perfil` e `userId` (sem `refreshToken`). `login` (`URLSessionBeneficiosAPI.swift` L41-51) só decodifica `accessToken` e `expiresAt`. Ao expirar ou receber `401`, `AppViewModel` limpa o Keychain e retorna ao login. `README.md` L82 declara explicitamente: *"Sem refresh nem revogação de JWT; sessão expira e volta ao login."* | Coerente com SPEC §9 item 4: *"Reutilizar Keychain e a política do app. Se não houver refresh seguro, solicitar novo login quando necessário."* |
| **Distinção de erros de OTP** | **Ausente.** | `APIError.swift` e `ErrorMessageMapper.swift` não têm casos nem mensagens para OTP inválido, expirado ou com tentativas esgotadas. Além disso, `ErrorMessageMapper.swift` L40-42 usa mensagem única para `422` de compra (`"Compra não permitida: saldo insuficiente ou categoria incompatível."`) porque as fixtures capturadas do backend `30b1016` retornavam o mesmo `detail`. | Em M7, o diagnóstico consumirá o serviço Python (`benefits-intelligence`), que devolve `status` e `reasonCode` canônicos (ex.: `INSUFFICIENT_FUNDS`, `CATEGORY_MISMATCH`, `PENDING_CONFIRMATION`, `EXPIRED`, `EXHAUSTED`), superando a ambiguidade do `422` na camada de explicação sem depender de inferência no app. |

---

## 4. Execução das suítes de teste no ambiente local

### Ambiente observado

- `swift --version`: Apple Swift `6.4.4` (`arm64-apple-macosx27.2.0`)
- `xcodebuild -version`: Xcode `27.3` (Build `27C47`) — *nota: o CI usa Xcode `26.6`; não há evidência de regressão de compilação no Xcode 27.3, mas a compatibilidade com Xcode `26.6` não foi retestada localmente.*
- `xcodegen --version`: `2.49.1` (não executado para manter o clone estritamente *read-only*, pois `BeneficiosApp.xcodeproj` já estava presente).
- Simuladores disponíveis: runtimes `iOS 26.5` (incluindo `iPhone 17 Pro`, UDID `3615D189-775B-44E6-973A-DAB297EEEE83`) e `iOS 27.2`.

### Comandos executados e resultados reais

1. **Verificação de ATS (`scripts/check-ats.sh`):**
   - Comando: `cd ../beneficios-ios && scripts/check-ats.sh`
   - Resultado: **exit 0** — `OK: Release sem exceção ATS e com https`.

2. **SwiftPM (`swift test`, macOS, scratch isolado fora do clone):**
   - Comando: `cd ../beneficios-ios && swift test --scratch-path /tmp/beneficios-ios-spm`
   - Resultado: **exit 0** — `BeneficiosCoreTests.xctest`: **45 testes executados, 1 skipped** (`StoreTests.testKeychainOverwriteClearAndCorruption` — `"Test skipped - Keychain testado no simulador iOS"`), **0 falhas** (0,059 s).

3. **Xcode (`xcodebuild test`, Simulador iOS 26.5 / iPhone 17 Pro, derivedData fora do clone):**
   - Comando:
     ```sh
     cd ../beneficios-ios && \
     xcodebuild test -project BeneficiosApp.xcodeproj -scheme BeneficiosApp \
       -destination 'id=3615D189-775B-44E6-973A-DAB297EEEE83' \
       -derivedDataPath /tmp/beneficios-ios-dd \
       -resultBundlePath /tmp/beneficios-ios-test.xcresult
     ```
   - Resultado: **exit 0 (`** TEST SUCCEEDED **`)**:
     - `AppTests.xctest`: **57 testes executados, 0 falhas** (0,099 s)
     - `BeneficiosCoreTests.xctest`: **45 testes executados, 0 falhas, 0 skipped** (incluindo `testKeychainOverwriteClearAndCorruption` no simulador) (0,159 s)
     - **Total verificado:** **102 testes executados, 0 falhas, 0 skipped**.

4. **Integridade read-only:**
   - `git -C ../beneficios-ios status -sb` após todos os comandos: `## main...origin/main` (nenhum arquivo modificado ou criado no clone).

### O que NÃO rodou (limitações explícitas)

- **Testes contra backend vivo** (`beneficios-api` local ou demonstração hospedada): não existem no repositório nem foram executados; todas as suítes usam `FakeURLProtocol` + fixtures gravadas da revisão `30b1016` e `MockBeneficiosAPI`.
- **`XCUITest`:** não existe target de UI tests no `project.yml` atual (apenas `accessibilityIdentifier`s documentados em `docs/UI.md`).
- **Dispositivo físico iOS:** não testado; execução restrita ao simulador iOS 26.5.
- **Compilação em Xcode `26.6`:** a máquina local tem Xcode `27.3`; a validação com Xcode `26.6` permanece restrita ao GitHub Actions (`macos-26`).

---

## 5. Lacunas e recomendações para M7 (sem iniciar implementação agora)

- **Hipótese de integração:** a estrutura modular (`BeneficiosCore` sem dependências externas + `App/` com `@Observable` e `SessionStore` no Keychain) permite adicionar um cliente separado para o serviço `benefits-intelligence` (com `INTELLIGENCE_API_BASE_URL` validada por `APIConfiguration` e reutilização do `accessToken` do colaborador) sem acoplar regras de IA às Views e sem alterar as telas de `RH` e `ESTABELECIMENTO`.
- **Lacunas objetivas para M7:**
  1. Novo protocolo/cliente em `BeneficiosCore` para `GET /v1/attempts`, `POST /v1/diagnoses`, `POST /v1/diagnoses/stream` (eventos `progress`/`result`/`error`) e `GET /v1/merchants/nearby` (após M4/M6).
  2. Ponto de entrada em `CollaboratorView` ("Tentativas recentes" independente do extrato, conforme SPEC §9), preservando limpeza de estado no logout/troca de usuário (`AppViewModel.onSessionEnded`).
  3. Target de `XCUITest` em `project.yml` para cumprir o aceite de M7 no simulador contra serviços locais reais.
  4. Alinhamento prévio sobre se `beneficios-ios` receberá refresh token ou permanecerá com re-login em `401` (SPEC §9 item 4 já autoriza manter re-login).
