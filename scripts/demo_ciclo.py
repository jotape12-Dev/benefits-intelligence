"""Ciclo local: recusas no Java viram alerta no painel. Compras e relatos são fictícios."""

import json
import sys
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx

from app.operations import load_reports, load_units
from app.operations.contract import UNITS, ZONE
from scripts.ciclo import CATALOG, RESTAURANT, evaluate, java_windows, publish, synthetic_history
from scripts.demo_ops import BASE, get
from scripts.m5_generate import generate_dataset
from scripts.scenarios import (
    FOOD,
    LOCAL_DIR,
    MEAL,
    LocalJava,
    ScenarioError,
    locked,
    origin,
    require,
    validate_environment,
)

ALERTS = LOCAL_DIR / "ops/ciclo.jsonl"
WORK = LOCAL_DIR / "ciclo"
# Entrada de relatos: JSONL lido por app.operations.load_reports (reportId, reportedAtUtc,
# merchantId do catálogo, text). Aqui só o roteiro escreve. É o ponto a trocar quando o relato
# vier do app.
REPORTS = WORK / "relatos.jsonl"
TEXTS = (
    "Relato sintético: o caixa disse que a categoria da minha carteira não serve nesta loja.",
    "Relato sintético: tentei pagar com alimentação e a compra foi recusada.",
)
HOUR_MARGIN = timedelta(seconds=90)


@dataclass(frozen=True)
class Purchase:
    """O valor identifica a compra do roteiro no dia. É assim que a repetição não duplica."""

    cents: int
    wallet: str
    expected: int
    shop: str = "estabelecimento.demo"


FOUR = [Purchase(1101 + i, FOOD, 422) for i in range(4)]
# A sexta recusa é a de refeição no mercado: por ela o app chega à lista em que a loja aparece.
REST = [
    *(Purchase(1105 + i, FOOD, 422) for i in range(2)),
    *(Purchase(1201 + i, MEAL, 201) for i in range(6)),
    Purchase(1301, MEAL, 422, "estabelecimento.mercado"),
]
AFTER_ALERT = [Purchase(1107, FOOD, 422), Purchase(1207, MEAL, 201)]


class Cycle:
    def __init__(self, java: LocalJava, api: httpx.Client, day: date, base: Path) -> None:
        self.java, self.api, self.day = java, api, day
        self.user = java.login("colaborador.demo")
        self.operator = Path(".local/ops_token").read_text().strip()
        self.service = Path(".local/operacao_token").read_text().strip()
        self.units = load_units(base / "units.json")
        self.history = synthetic_history(base / "aggregates.jsonl", day)
        self.shop = CATALOG[RESTAURANT]

    def attempts_today(self) -> list[dict[str, Any]]:
        return [
            row
            for row in self.java.attempts(self.user)
            if datetime.fromisoformat(row["occurredAt"]).astimezone(ZONE).date() == self.day
        ]

    def results(self, purchases: list[Purchase]) -> list[tuple[str, str | None]]:
        rows = {row["amountCents"]: row for row in self.attempts_today()}
        return [(rows[p.cents]["status"], rows[p.cents].get("reasonCode")) for p in purchases]

    def buy(self, purchases: list[Purchase], done: set[int]) -> int:
        missing = [p for p in purchases if p.cents not in done]
        tokens = {shop: self.java.login(shop) for shop in {p.shop for p in missing}}
        for p in missing:
            self.java.call(
                "/compras",
                tokens[p.shop],
                payload={"carteiraId": p.wallet, "valorCentavos": p.cents},
                key=f"ciclo-{self.day}-{p.cents}",
                expected=p.expected,
            )
        return len(missing)

    def credit(self) -> None:
        balances, _ = self.java.financial(self.user)
        rh = self.java.login("rh.demo")
        for wallet in (MEAL, FOOD):
            if balances[wallet] < 20000:
                self.java.call(
                    f"/carteiras/{wallet}/creditos",
                    rh,
                    payload={"valorCentavos": 20000},
                    expected=201,
                )

    def collect(self) -> dict[str, Any]:
        """Uma coleta: Java por HTTP, regra atual, arquivo do painel. Devolve a linha da loja."""
        response = self.java.client.get(
            "/operacao/agregados",
            params={"dia": self.day.isoformat()},
            headers={"X-Operacao-Token": self.service},
        )
        require(
            response.status_code == 200, f"Agregados do Java: HTTP {response.status_code}, não 200."
        )
        payload = response.json()
        records = evaluate(
            java_windows(payload, self.day, WORK / "java.jsonl"),
            self.history,
            load_reports(REPORTS),
            self.units,
            self.day,
            datetime.fromisoformat(payload["generatedAtUtc"]),
        )
        publish(records, ALERTS)
        rows = self.panel(records)
        return next(dict(row) for row in rows if row["merchantId"] == self.shop)

    def panel(self, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Espera o painel servir esta coleta. Em volume montado, a troca do arquivo demora a ser
        vista pelo contêiner e, por um instante, ele pode nem encontrar o arquivo (HTTP 503)."""
        expected = {r["id"]: (r["displayStatus"], r["evidence"]) for r in records}
        deadline = time.monotonic() + 10
        while True:
            try:
                rows: list[dict[str, Any]] = get(self.api, BASE, self.operator)["items"]
                if {r["id"]: (r["displayStatus"], r["evidence"]) for r in rows} == expected:
                    return rows
            except ScenarioError:
                if time.monotonic() > deadline:
                    raise
            require(time.monotonic() < deadline, "O painel não mostrou a última coleta.")
            time.sleep(0.3)

    def nearby_status(self) -> str:
        unit = UNITS[self.shop]
        items = get(
            self.api,
            "/v1/merchants/nearby",
            self.user,
            category=unit["category"],
            neighborhood=unit["neighborhood"],
        )["items"]
        return str(next(m["statusLabel"] for m in items if m["merchantId"] == self.shop))

    def report(self) -> None:
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        rows = [
            {
                "reportId": f"CICLO-{self.day}-{n}",
                "reportedAtUtc": now,
                "merchantId": self.shop,
                "neighborhoodHint": None,
                "text": text,
            }
            for n, text in enumerate(TEXTS, 1)
        ]
        REPORTS.write_text(
            "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
        )

    def no_alert(self, row: dict[str, Any], why: str) -> None:
        status = self.nearby_status()
        require(
            row["displayStatus"] == "INSUFFICIENT_DATA" and status == "dados insuficientes",
            f"Alerta inesperado: {why}",
        )
        print(f"Sem alerta · {why}. Alternativas: {status}.")

    def run(self) -> None:
        done = {row["amountCents"] for row in self.attempts_today()}
        script = {p.cents for p in [*FOUR, *REST, *AFTER_ALERT]}
        if script <= done and REPORTS.exists() and f"CICLO-{self.day}-1" in REPORTS.read_text():
            print("Roteiro de hoje já feito: nenhuma compra ou relato novo, só outra coleta.")
        else:
            REPORTS.write_text("", encoding="utf-8")
            self.credit()
            self.buy(FOUR, done)
            row = self.collect()
            if done:
                print("Já havia tentativas hoje: a checagem de 4 eventos ocultos foi pulada.")
            else:
                require(row["evidence"]["categoryDeclines"] is None, "4 eventos foram publicados.")
                self.no_alert(row, "4 recusas na loja, contagem oculta pelo Java")
            self.buy(REST, done)
            row = self.collect()
            require(
                (row["evidence"]["categoryDeclines"] or 0) >= 5,
                "As recusas ficaram em horas diferentes e parte está oculta. "
                "Repita com CICLO_DATASET=ciclo2 make demo-ciclo.",
            )
            self.no_alert(
                row, f"{row['evidence']['categoryDeclines']} recusas publicadas, nenhum relato"
            )
            self.report()
            self.collect()
            # As mesmas compras de antes do alerta: recusa por categoria e aprovação.
            self.buy(AFTER_ALERT, done)
            require(
                self.results(AFTER_ALERT) == self.results([FOUR[0], REST[2]]),
                "A compra mudou de resultado com o alerta aberto.",
            )
            print(
                "Com o alerta aberto, alimentação segue recusada (422) e refeição aprovada (201)."
            )
        row = self.collect()
        evidence = row["evidence"]
        require(
            row["displayStatus"] == "UNDER_VERIFICATION"
            and row["signal"] == "CATEGORY_MISMATCH"
            and evidence["source"] == "JAVA_API"
            and evidence["referenceSource"] == "SYNTHETIC",
            "O alerta de categoria não apareceu no painel.",
        )
        print(
            f"Alerta {row['id']} · {row['unitName']} · {evidence['categoryDeclines']} recusas por "
            f"categoria em {row['sampleSize']} aprovações e recusas por categoria (Java, só horas "
            f"publicadas, {evidence['hiddenWindows']} ocultas) · "
            f"{evidence['reportCount']} relatos sintéticos · referência "
            f"{evidence['referenceValue']:.1%} (histórico sintético)"
        )
        print(f"Tentativas do colaborador no dia: {len(self.attempts_today())}.")
        status = self.nearby_status()
        closed = row["state"] in {"DISMISSED", "RESOLVED"}
        require(
            status == ("dados insuficientes" if closed else "informação em verificação"),
            "Alternativas divergem do alerta.",
        )
        print(f"Alternativas em {row['neighborhood']}: {row['unitName']} · {status}.")


def wait_for_room() -> None:
    """O Java oculta horas com 1 a 4 tentativas: o roteiro precisa caber em uma hora só."""
    now = datetime.now(UTC)
    end = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    if end - now < HOUR_MARGIN:
        seconds = int((end - now).total_seconds()) + 2
        print(f"Fim da hora. Aguardando {seconds} s para as recusas ficarem na mesma janela.")
        time.sleep(seconds)


def main() -> None:
    java_url, api_url = (origin(binding) for binding in sys.argv[1:])
    validate_environment(java_url, api_url)
    WORK.mkdir(parents=True, exist_ok=True)
    REPORTS.touch()
    # O painel lista relatos de outro arquivo. Aqui eles só contam para a regra.
    ALERTS.with_name("ciclo-relatos.jsonl").touch()
    with (
        locked(),
        TemporaryDirectory(dir=WORK) as tmp,
        httpx.Client(base_url=java_url, trust_env=False) as java,
        httpx.Client(base_url=api_url, trust_env=False) as api,
    ):
        generate_dataset(20261215, Path(tmp))
        wait_for_room()
        Cycle(LocalJava(java), api, datetime.now(ZONE).date(), Path(tmp)).run()


if __name__ == "__main__":
    try:
        main()
    except ScenarioError as exc:
        sys.exit(str(exc))
    except httpx.HTTPError as exc:
        sys.exit(f"Falha de transporte local: {type(exc).__name__}.")
