#!/usr/bin/env bash
# Reprodução M0 com usuários fictícios do seed local (R__seed_local_users.sql). Nunca aponta para Railway.
set -uo pipefail
B=${BASE_URL:-http://127.0.0.1:18080}; T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
W=10000000-0000-0000-0000-000000000001   # carteira REFEICAO do colaborador.demo
DB() { DOCKER_HOST=unix://$HOME/.colima/default/docker.sock docker exec ${DB_CONTAINER:-trilho-repro-db} psql -U beneficios -d beneficios -At -c "$1"; }
tok() { curl -s $B/auth/login -H 'Content-Type: application/json' -d "{\"username\":\"$1\",\"password\":\"password\"}" | python3 -I -c 'import json,sys;print(json.load(sys.stdin)["accessToken"])'; }
call() { local label=$1; shift; echo "--- $label"; curl -s -o "$T/body" -w 'HTTP %{http_code}\n' "$@"; python3 -I -c 'import sys;print(open(sys.argv[1]).read()[:400])' "$T/body"; }
buy() { call "$1" -X POST $B/compras -H "Authorization: Bearer $2" -H "Idempotency-Key: $3" -H 'Content-Type: application/json' -d "{\"carteiraId\":\"$W\",\"valorCentavos\":$4}"; }
snap() { echo "    [db] lancamento=$(DB "SELECT string_agg(tipo||':'||valor_centavos, ',' ORDER BY id) FROM lancamento WHERE carteira_id='$W'") | idem=$(DB "SELECT count(*) FROM compra_idempotencia") | pend=$(DB "SELECT string_agg(estado||':'||valor_centavos||':t'||tentativas, ',') FROM compra_pendente") | saldo=$(DB "SELECT COALESCE(SUM(CASE WHEN tipo IN ('CREDITO','ESTORNO') THEN valor_centavos ELSE -valor_centavos END),0) FROM lancamento WHERE carteira_id='$W'")"; }

RH=$(tok rh.demo@example.invalid); COL=$(tok colaborador.demo@example.invalid)
EST=$(tok estabelecimento.demo@example.invalid); MER=$(tok estabelecimento.mercado@example.invalid)
echo "tabelas: $(DB "SELECT string_agg(tablename, ',' ORDER BY tablename) FROM pg_tables WHERE schemaname='public'")"
call "credito RH 30000" -X POST $B/carteiras/$W/creditos -H "Authorization: Bearer $RH" -H "Idempotency-Key: k-credito" -H 'Content-Type: application/json' -d '{"valorCentavos":30000}'; snap
buy "ACEITA 1500 (REFEICAO)" "$EST" k-ok 1500; snap
buy "REPLAY ACEITA mesma chave" "$EST" k-ok 1500; snap
buy "RECUSA saldo 29000" "$EST" k-saldo 29000; snap
buy "RECUSA categoria (mercado ALIMENTACAO em carteira REFEICAO)" "$MER" k-cat 100; snap
buy "REPLAY recusa categoria mesma chave" "$MER" k-cat 100; snap
buy "PENDENTE 20000" "$EST" k-pend 20000; snap
buy "REPLAY pendente" "$EST" k-pend 20000; snap
call "extrato colaborador" $B/carteiras/me/extrato -H "Authorization: Bearer $COL"
echo "--- confirmacoes (campo codigo presente? ver abaixo, valor ocultado)"
curl -s $B/carteiras/me/confirmacoes -H "Authorization: Bearer $COL" > "$T/conf"
python3 -I -c 'import json,sys;d=json.load(open(sys.argv[1]));[x.__setitem__("codigo","<REDACTED len=%d>"%len(x["codigo"])) for x in d];print(d)' "$T/conf"
PID=$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))[0]["compraPendenteId"])' "$T/conf")
CODE=$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))[0]["codigo"])' "$T/conf")
call "OTP errado" -X POST $B/compras/$PID/confirmar -H "Authorization: Bearer $EST" -H 'Content-Type: application/json' -d '{"codigo":"000000"}'; snap
call "OTP correto" -X POST $B/compras/$PID/confirmar -H "Authorization: Bearer $EST" -H 'Content-Type: application/json' -d "{\"codigo\":\"$CODE\"}"; snap
call "extrato final" $B/carteiras/me/extrato -H "Authorization: Bearer $COL"
