import argparse
from pathlib import Path

from app.operations.contract import EXAMPLES, read_alerts

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path, nargs="?", default=EXAMPLES)
    parser.add_argument("--detector", action="store_true", help="Exigir estado OPEN e versão 1")
    args = parser.parse_args()
    try:
        rows = read_alerts(args.path, detector=args.detector)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"{len(rows)} alertas válidos")
