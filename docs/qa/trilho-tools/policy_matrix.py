"""Matriz QA (Trilho): perguntas de política x usuário 0/8 compras x rota normal/stream. Só loopback."""
import json, sys, urllib.request, urllib.error
J, B = sys.argv[1], sys.argv[2]
assert all(u.startswith(("http://127.0.0.1", "http://localhost")) for u in (J, B))
QS = [
    ("Posso usar a carteira de Alimentação em um estabelecimento só de Refeição?", ("beneficios-demo", "1", "2.1")),
    ("Se eu não tiver saldo suficiente na carteira, o sistema debita parcial?", ("beneficios-demo", "1", "1.1")),
    ("Qual é a regra vigente hoje para confirmação por código em compras de alto valor?", ("beneficios-demo", "2", "3.1")),
    ("Quais são as regras vigentes de aceitação do benefício na rede credenciada?", ("beneficios-demo", "1", "5.1")),
    ("O que acontece se o saldo não for suficiente para a compra?", ("beneficios-demo", "1", "1.1")),
]
def req(url, body=None, tok=None):
    r = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                               headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + tok} if tok else {})})
    try:
        with urllib.request.urlopen(r, timeout=60) as x: return x.status, x.read().decode()
    except urllib.error.HTTPError as e: return e.code, e.read().decode()
def login(u): return json.loads(req(J + "/auth/login", {"username": u + "@example.invalid", "password": "password"})[1])["accessToken"]
def attempts(t):
    s, b = req(J + "/carteiras/me/tentativas?limit=50", tok=t); return len(json.loads(b)["items"])
def cites(body): return {(e.get("document"), e.get("version"), e.get("section")) for e in body.get("evidence", []) if e.get("type") == "POLICY"}
def stream_result(raw):
    for blk in raw.strip().split("\n\n"):
        ev = [l[6:].strip() for l in blk.splitlines() if l.startswith("event:")]
        data = [l[5:].strip() for l in blk.splitlines() if l.startswith("data:")]
        if ev and ev[0] == "result": return json.loads("\n".join(data))
    return {"outcome": "SEM_RESULT"}
rows, bad = [], 0
for user in ["colaborador.outro", "colaborador.demo"]:
    t = login(user); n0 = attempts(t)
    for q, exp in QS:
        for route in ["/v1/diagnoses", "/v1/diagnoses/stream"]:
            s, b = req(B + route, {"question": q}, t)
            body = (stream_result(b) if route.endswith("stream") else json.loads(b)) if s == 200 else {"outcome": f"HTTP {s}"}
            ok = body.get("outcome") == "EXPLAINED" and exp in cites(body)
            bad += not ok
            print(f"{'OK ' if ok else 'ERR'} {user[12:]:6} n={n0} {route[3:]:18} {body.get('outcome'):18} {sorted(cites(body))} | {q[:55]}")
    assert attempts(t) == n0, "tentativas mudaram"
print("falhas:", bad)
