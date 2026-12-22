#!/bin/sh
# Executar na raiz da worktree. O detector usa sua própria versão de app.operations.
set -eu
root=$PWD
py=$root/.venv/bin/python
if [ ! -x "$py" ]; then
    echo "Ambiente Python ausente. Execute make demo (ou make install)." >&2
    exit 1
fi
ref=6faa597fc39b5284b1c95e821df2cea4f6921c92
mkdir -p .local
source_repo=$root
if ! git cat-file -e "$ref^{commit}" 2>/dev/null; then
    source_repo=$root/.local/detector.git
    if [ ! -d "$source_repo" ]; then
        git init --bare "$source_repo" >/dev/null
    fi
    git -C "$source_repo" fetch --depth 1 https://github.com/jotape12-Dev/benefits-intelligence.git "$ref"
fi
mkdir -p .local/ops
tmp=$(mktemp -d "$root/.local/m6.XXXXXX")
trap 'rm -rf "$tmp"' EXIT
git -C "$source_repo" archive "$ref" app scripts evals > "$tmp/source.tar"
tar -xf "$tmp/source.tar" -C "$tmp"
"$py" scripts/m5_generate.py --seed 20261215 --out-dir "$tmp/m5" > "$tmp/manifest.json"
cmp "$tmp/m5/units.json" fixtures/m5/units.json
cmp "$tmp/m5/incidents_ground_truth.jsonl" fixtures/m5/incidents_ground_truth.jsonl
(
    cd "$tmp"
    "$py" -m scripts.export_ops --data-dir m5 --out "$root/.local/ops.jsonl"
    "$py" -m scripts.export_ops --data-dir m5 --end 2026-12-09 --out "$root/.local/balance.jsonl"
    "$py" -m evals.m5_eval --data-dir m5 --out "$root/.local/d14.json" > /dev/null
)
"$py" -m scripts.validate_ops --detector .local/ops.jsonl
PYTHONPATH="$tmp" "$py" scripts/project_ops_dev.py --root "$root" --out "$tmp/dev"
cp "$tmp/dev/groups.jsonl" .local/dev-groups.jsonl
cp "$tmp/dev/review.jsonl" .local/dev-review.jsonl
"$py" -m scripts.validate_ops --detector .local/dev-groups.jsonl
PYTHONPATH="$tmp" "$py" fixtures/demo/group.py
"$py" - <<'PY'
import json
import hashlib
from pathlib import Path
from app.operations.contract import UNITS, read_alerts

# Um segundo corte temporal para demonstrar o controle de saldo, sem alterar o lote original.
(balance,) = (
    row for row in read_alerts(Path(".local/balance.jsonl"), detector=True)
    if UNITS[row["merchantId"]]["unitCode"] == "unit-047"
    and row["displayStatus"] == "RECENT_ACTIVITY"
)
dev = Path(".local/dev-groups.jsonl")
if hashlib.sha256(dev.read_bytes()).hexdigest() != "9e181631c082c183687f1d3d551173bd8e8da2bbc5782fcae3ba2c0ecc0db61d":
    raise ValueError("Exportação dev diferente da fornecida pelo Vitral para a0160ca")
out = Path(".local/ops/m6.tmp")
out.write_text(Path(".local/ops.jsonl").read_text() + json.dumps(balance) + "\n"
               + dev.read_text() + Path(".local/ops/group.jsonl").read_text())
read_alerts(out, detector=True)
out.replace(".local/ops/m6.jsonl")
PY
"$py" -m scripts.validate_ops --detector .local/ops/m6.jsonl
