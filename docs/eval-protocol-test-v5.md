# Protocolo pré-registrado — execução única do test-v5 (M4, D17)
- Código: main neste commit (contém feat/wire f44dd4c, aprovado em docs/review-final-a384c38.md). Dados de 7c8f145: cases 41e963c8fd70…, scenarios 6450772b668a….
- A e B 1 execução; C (qwen2.5:7b-instruct local, --c-mode live sem --live-explanation) 3 repetições, todas reportadas. Prazo 8 s; Ollama aquecido e exclusivo; custo externo 0.
- Sem alteração após ver resultados. Uma rodada só: metas não atingidas são publicadas.
- Limitações declaradas antes: dados sintéticos, Java simulado, 50 casos; pergunta sobre compra sem attemptId pode receber política (regressão inversa); no modo regras (padrão do produto) poucas políticas são respondidas; fonte às vezes é a seção vizinha; datas numéricas tendem a ser lidas como consulta de compra; o v5 não mede o defeito de data relativa do caso 045 do v4; proximidades de sentido residuais com o dev; Hit@3 não comparável com v4.
