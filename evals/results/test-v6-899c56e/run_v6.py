"""Execução única do test-v6 (Trilho). Rodar a partir do worktree em 25da4d8."""
import hashlib, json, os, platform, subprocess, sys, urllib.request
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0, os.getcwd())
from evals.dev import postgres

S = Path("../bi-trilho-sealed-v6")
EXPECTED = {"cases.jsonl": "6717189a87a64bf71a0814619645ff106d766e6fc6de030d5d5871a51f29d463",
            "scenarios.json": "e3b57f76addde6f2b0cccd64ddd570d5dff5951ba11fa11c91cf23c10feed2b8",
            "build_v6.py": "28d58323af55ba22fd83d6b3487e31189a6e6bc27f56022faeaf1c7df6aeb314"}
for name, sha in EXPECTED.items():
    got = hashlib.sha256((S / name).read_bytes()).hexdigest()
    if got != sha:
        sys.exit(f"HASH DIVERGENTE {name}: {got}")
rev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
if not rev.startswith("25da4d8"):
    sys.exit(f"commit inesperado {rev}")
if subprocess.check_output(["git", "status", "--porcelain"], text=True).strip():
    sys.exit("worktree sujo")
R = Path(f"evals/results/test-v6-{rev[:7]}"); R.mkdir(parents=True, exist_ok=True)
log = open(R / "run.log", "w")
def sh(cmd, env=None):
    log.write("$ " + " ".join(cmd) + "\n"); log.flush()
    subprocess.run(cmd, check=True, stdout=log, stderr=subprocess.STDOUT, env=env)
cond = [datetime.now(timezone.utc).isoformat(), rev] + [f"{EXPECTED[n]}  {n} (lacrado)" for n in EXPECTED]
cond += [subprocess.check_output(["ollama", "list"], text=True),
         subprocess.check_output(["sysctl", "-n", "hw.model", "hw.memsize", "machdep.cpu.brand_string"], text=True),
         platform.platform(), subprocess.check_output(["uptime"], text=True),
         "Parâmetros: --split test --allow-frozen-test; A,B 1x; C --c-mode live (sem --live-explanation) 3x; timeout 8000 ms; qwen2.5:7b-instruct; Ollama 127.0.0.1:11434; custo externo 0."]
py = sys.executable
base = [py, "-m", "evals.run_variants", "--cases", str(S / "cases.jsonl"), "--scenarios", str(S / "scenarios.json"),
        "--split", "test", "--allow-frozen-test"]
with postgres() as url:
    env = {**os.environ, "DATABASE_URL": url}
    sh(base + ["--variants", "A", "B", "--out-dir", str(R / "ab")], env)
    body = json.dumps({"model": "qwen2.5:7b-instruct", "prompt": "ok", "stream": False, "options": {"num_predict": 1}}).encode()
    urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:11434/api/generate", body, {"Content-Type": "application/json"}), timeout=120).read()
    cond.append("Aquecimento: 1 geração curta antes de C1. " + subprocess.check_output(["curl", "-s", "http://127.0.0.1:11434/api/ps"], text=True))
    for i in (1, 2, 3):
        sh(base + ["--variants", "C", "--c-mode", "live", "--timeout-ms", "8000", "--out-dir", str(R / f"c{i}")], env)
cond += [datetime.now(timezone.utc).isoformat(), subprocess.check_output(["uptime"], text=True)]
(R / "CONDITIONS.txt").write_text("\n".join(cond) + "\n")
for name, pred in [("ab-A", R / "ab/test_variant_A.jsonl"), ("ab-B", R / "ab/test_variant_B.jsonl")] + \
                  [(f"c{i}-C", R / f"c{i}/test_variant_C.jsonl") for i in (1, 2, 3)]:
    with open(R / f"score-{name}.log", "w") as fh:
        subprocess.run([py, "evals/run_eval.py", "--cases", str(S / "cases.jsonl"), "--predictions", str(pred), "--split", "test",
                        "--run-id", f"test-v6-{rev[:7]}-{name}", "--output-dir", str(R / "score" / name), "--no-fail-on-gate"],
                       check=True, stdout=fh, stderr=subprocess.STDOUT)
print("DONE", R)
