from pathlib import Path

import httpx
import pytest
import yaml

from app.integrations.java import PATH
from scripts import scenarios
from scripts.build_java import build


@pytest.mark.parametrize(
    "binding",
    [
        "https://example.invalid",
        "0.0.0.0:8080",
        "127.0.0.1:70000",
        "127.0.0.1:8080@example.invalid",
        "[::]:8000",
        "",
    ],
)
def test_loopback_only(binding: str) -> None:
    with pytest.raises(scenarios.ScenarioError):
        scenarios.origin(binding)


@pytest.mark.parametrize(
    "variable", ["BASE_URL", "JAVA_API_BASE_URL", "JAVA_BASE_URL", "API_BASE_URL"]
)
def test_no_remote_seed(variable: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(variable, "https://example.invalid")
    with pytest.raises(scenarios.ScenarioError):
        scenarios.validate_environment("http://127.0.0.1:8080", "http://127.0.0.1:8000")


def test_requires_commit(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="SHA"):
        build(tmp_path, "feat/attempt-evidence")


def test_missing_m1() -> None:
    with httpx.Client(
        base_url="http://127.0.0.1",
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"paths": {}})),
    ) as client:
        with pytest.raises(scenarios.ScenarioError, match="M1 indisponível"):
            scenarios.LocalJava(client).attempts("fake")


@pytest.mark.parametrize("change", ["balance", "entry", "attempt"])
def test_reject_changed_snapshot(change: str) -> None:
    changed = False

    def java(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/v3/api-docs":
            return httpx.Response(200, json={"paths": {PATH: {}}})
        if path == PATH:
            rows = [{"attemptId": "a"}] if changed and change == "attempt" else []
            return httpx.Response(200, json={"items": rows})
        if path.endswith("saldo"):
            cents = 1 if changed and change == "balance" else 0
            return httpx.Response(200, json=[{"carteiraId": "a", "saldoCentavos": cents}])
        entries = [{"id": 1 if changed and change == "entry" else 2}]
        return httpx.Response(200, json={"totalPages": 1, "totalElements": 1, "content": entries})

    def api(request: httpx.Request) -> httpx.Response:
        nonlocal changed
        changed = True
        return httpx.Response(503)

    with (
        httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(java)) as j,
        httpx.Client(base_url="http://127.0.0.1", transport=httpx.MockTransport(api)) as a,
    ):
        with pytest.raises(scenarios.ScenarioError, match="mudaram"):
            scenarios.demo(scenarios.LocalJava(j), "fake", a, {"A": {"question": "?"}})


def test_prepare_ops_without_python_environment(tmp_path: Path) -> None:
    import subprocess

    script = Path("scripts/prepare_ops.sh").resolve()
    result = subprocess.run(
        ["sh", str(script)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={"GIT_CEILING_DIRECTORIES": str(tmp_path.parent)},
    )
    assert result.returncode == 1
    assert "Ambiente Python ausente" in result.stderr and "make demo" in result.stderr
    assert "fatal:" not in result.stderr
    assert not (tmp_path / ".local").exists()


def test_api_container_can_name_the_docker_host() -> None:
    # Só o Docker Desktop resolve este nome sozinho. Sem isso, live cai para regras no Colima.
    api = yaml.safe_load(Path("compose.yaml").read_text())["services"]["api"]
    assert "host.docker.internal:host-gateway" in api["extra_hosts"]
