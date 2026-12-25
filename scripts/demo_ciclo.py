"""Ciclo local: recusas no Java viram alerta no painel. Compras e relatos são fictícios."""

import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

import httpx

from app.operations import MerchantReport, load_reports, load_units
from app.operations.contract import UNITS, ZONE
from app.operations.shops import CATALOG, RESTAURANT
from scripts.ciclo import evaluate, java_windows, publish, synthetic_history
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
# Relato sintético do roteiro. Os do app ficam no BI e chegam por GET /v1/ops/app-reports.
REPORTS = WORK / "relatos.jsonl"
SYNTHETIC_TEXT = (
    "Relato sintético: o caixa disse que a categoria da minha carteira não serve nesta loja."
)
# Enviados pelo roteiro na mesma rota do app. Com RELATO=app, quem escreve é a pessoa no app.
APP_TEXTS = (
    "Tentei almoçar aqui e a compra não passou.",
    "Voltei mais tarde e não passou de novo.",
)
APP_WAIT = timedelta(minutes=10)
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
                    # Chave nova a cada vez: o mesmo dia pode precisar de outro crédito.
                    key=f"ciclo-credito-{uuid4()}",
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
            [*load_reports(REPORTS), *self.app_reports()],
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

    def app_reports(self) -> list[MerchantReport]:
        items = get(self.api, "/v1/ops/app-reports", self.operator)["items"]
        return [
            MerchantReport(
                item["reportId"],
                datetime.fromisoformat(item["reportedAt"]),
                item["merchantId"],
                None,
                item["text"],
                person=str(item["person"]),
                category_confirmed=True,
            )
            for item in items
        ]

    def reported_today(self) -> bool:
        return any(
            r.merchant_id == self.shop and r.reported_at_utc.astimezone(ZONE).date() == self.day
            for r in self.app_reports()
        )

    def send(self, text: str, cents: int, token: str = "") -> int:
        attempt = next(r for r in self.attempts_today() if r["amountCents"] == cents)
        response = self.api.post(
            "/v1/reports",
            headers={"Authorization": "Bearer " + (token or self.user)},
            json={"attemptId": attempt["attemptId"], "text": text},
        )
        return response.status_code

    def expect(self, status: int, expected: int, what: str) -> None:
        require(status == expected, f"{what}: HTTP {status}, esperado {expected}.")

    def send_as_app(self) -> None:
        """Recusas da rota e a regra de uma pessoa: dois envios da mesma pessoa não bastam."""
        other = self.java.login("colaborador.outro")
        self.expect(self.send(APP_TEXTS[0], FOUR[0].cents, other), 404, "Tentativa alheia")
        self.expect(self.send(APP_TEXTS[0], REST[2].cents), 422, "Compra aprovada")
        self.expect(self.send(APP_TEXTS[0], FOUR[0].cents), 201, "Primeiro relato")
        status = self.send(APP_TEXTS[1], FOUR[1].cents)
        if status == 429:
            print("Limite de 3 envios por minuto. Aguardando 61 s para o segundo relato.")
            time.sleep(61)
            status = self.send(APP_TEXTS[1], FOUR[1].cents)
        self.expect(status, 409, "Segundo relato da mesma pessoa")

    def wait_for_app(self) -> None:
        print(
            "Envie o relato pelo app: colaborador.demo, recusa de R$ 11,01 a R$ 11,06, "
            f"Relatar esta recusa. Aguardando até {APP_WAIT.seconds // 60} minutos.",
            flush=True,
        )
        deadline = time.monotonic() + APP_WAIT.total_seconds()
        while True:
            try:
                if self.reported_today():
                    break
            except httpx.TransportError:
                pass  # Conexão ociosa derrubada durante a espera. A próxima volta tenta de novo.
            require(
                time.monotonic() < deadline,
                "Nenhum relato chegou. Rode o comando de novo para continuar daqui.",
            )
            time.sleep(3)
        print("Relato do app recebido.")

    def report(self) -> None:
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        rows = [
            {
                "reportId": f"CICLO-{self.day}-1",
                "reportedAtUtc": now,
                "merchantId": self.shop,
                "neighborhoodHint": None,
                "text": SYNTHETIC_TEXT,
            }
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

    def purchases(self, done: set[int]) -> None:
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
        declines = row["evidence"]["categoryDeclines"] or 0
        require(
            declines >= 5,
            "As recusas ficaram em horas diferentes e parte está oculta. "
            "Repita com CICLO_DATASET=ciclo2 make demo-ciclo.",
        )
        self.no_alert(row, f"{declines} recusas publicadas, relatos insuficientes")

    def run(self, by_app: bool) -> None:
        """Cada etapa confere se já foi feita hoje. Repetir o comando só completa o que falta."""
        done = {row["amountCents"] for row in self.attempts_today()}
        repeated = {p.cents for p in [*FOUR, *REST, *AFTER_ALERT]} <= done
        if not {p.cents for p in [*FOUR, *REST]} <= done:
            REPORTS.write_text("", encoding="utf-8")
            self.purchases(done)
        synthetic = f"CICLO-{self.day}-1" in REPORTS.read_text(encoding="utf-8")
        reported = self.reported_today()
        if repeated and synthetic and reported:
            print("Roteiro de hoje já feito: nenhuma compra ou relato novo, só outra coleta.")
        if not reported and not by_app:
            self.send_as_app()
            if not synthetic:
                self.no_alert(self.collect(), "relatos de uma pessoa só; o segundo foi recusado")
        if not synthetic:
            self.report()
        if not reported and by_app:
            self.no_alert(self.collect(), "só o relato sintético")
            self.wait_for_app()
        self.collect()
        if not repeated:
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
            f"{evidence['reportCount']} relatos, {evidence['appReportCount']} do app · referência "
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
    mode = os.environ.get("RELATO", "roteiro")
    require(mode in {"roteiro", "app"}, "RELATO aceita só roteiro ou app.")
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
        Cycle(LocalJava(java), api, datetime.now(ZONE).date(), Path(tmp)).run(by_app=mode == "app")


if __name__ == "__main__":
    try:
        main()
    except ScenarioError as exc:
        sys.exit(str(exc))
    except httpx.HTTPError as exc:
        sys.exit(f"Falha de transporte local: {type(exc).__name__}.")
