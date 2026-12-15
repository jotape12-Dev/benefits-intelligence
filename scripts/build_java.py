"""Exporta um commit exato sem executar Maven no checkout do dono."""

import os
import re
import secrets
import shutil
import subprocess
import tarfile
from pathlib import Path
from tempfile import TemporaryDirectory

BASE = "f36ead7779e54a42a1e464703bddb5c0aef83d53"
LOCAL = Path(".local")


def build(clone: Path, ref: str) -> None:
    if not re.fullmatch(r"[a-z0-9_-]{1,32}", os.environ.get("JAVA_DATASET", "demo")):
        raise SystemExit("JAVA_DATASET inválido.")
    if not re.fullmatch(r"[0-9a-f]{7,40}", ref):
        raise SystemExit("JAVA_API_REF exige SHA de commit (7 a 40 hexadecimais).")
    git = ["git", "-C", str(clone)]
    ref = subprocess.check_output([*git, "rev-parse", "--verify", ref], text=True).strip()
    if subprocess.check_output([*git, "cat-file", "-t", ref], text=True).strip() != "commit":
        raise SystemExit("JAVA_API_REF não é commit.")
    LOCAL.mkdir(mode=0o700, exist_ok=True)
    with TemporaryDirectory(dir=LOCAL) as tmp:
        root = Path(tmp).resolve()
        archive = root / "src.tar"
        subprocess.run([*git, "archive", "--format=tar", "-o", archive, ref], check=True)
        with tarfile.open(archive) as source:
            source.extractall(root, filter="data")
        subprocess.run(["./mvnw", "-B", "-ntp", "-DskipTests", "package"], cwd=root, check=True)
        (jar,) = (root / "target").glob("*.jar")
        shutil.move(jar, LOCAL / "beneficios.jar")
    for name in ("java_password", "java_jwt", "java_otp"):
        path = LOCAL / name
        if not path.exists():
            with path.open("x") as f:
                f.write(secrets.token_hex(32))
    print("JAR Java", ref)


if __name__ == "__main__":
    os.umask(0o077)
    build(Path(os.getenv("JAVA_API_CLONE", "../beneficios-api")), os.getenv("JAVA_API_REF", BASE))
