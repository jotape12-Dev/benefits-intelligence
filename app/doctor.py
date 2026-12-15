import platform
import re
import shutil
import socket
import subprocess
import sys
from importlib.metadata import version

from app.config import Settings


def tool_version(*command: str) -> str | None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=10, check=True)
    except OSError, subprocess.SubprocessError:
        return None
    match = re.search(r"v?(\d+\.\d+(?:\.\d+)*)", result.stdout + result.stderr)
    return match[1] if match else None


def port_free(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def main() -> int:
    try:
        config = Settings()
    except ValueError:
        print("Configuração inválida. Revise as variáveis de ambiente.")
        return 1
    java = tool_version("java", "-version")
    docker = tool_version("docker", "version", "--format", "{{.Server.Version}}")
    plugin = tool_version("docker", "compose", "version", "--short")
    if not plugin and shutil.which("docker-compose"):
        plugin = tool_version("docker-compose", "version", "--short")
    checks = {
        f"Python {platform.python_version()}": sys.version_info[:2] == (3, 15),
        f"Docker Engine {docker or '-'}": docker is not None,
        f"Compose {plugin or '-'}": plugin is not None and int(plugin.split(".")[0]) >= 2,
        f"Java {java or '-'}": java is not None and java.startswith("17."),
        "JAVA_API_CLONE (mvnw)": (config.java_api_clone / "mvnw").is_file(),
        f"Java 127.0.0.1:{config.java_port} livre": (
            config.java_port != config.api_port and port_free(config.java_port)
        ),
        f"API 127.0.0.1:{config.api_port} livre": port_free(config.api_port),
    }
    for label, ok in checks.items():
        print(label, "OK" if ok else "FALHA")
    ios = (config.ios_clone / "Package.swift").is_file()
    print("IOS_CLONE [opcional M7]", "OK" if ios else "ausente")
    for name in ("fastapi", "psycopg", "ruff", "mypy", "pytest"):
        print(name, version(name))
    print(f"PostgreSQL {config.db_port}. O Compose não publica o banco no host.")
    return int(not all(checks.values()))


if __name__ == "__main__":
    sys.exit(main())
