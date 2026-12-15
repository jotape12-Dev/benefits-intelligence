"""Contrato comum ao detector e à fila operacional."""

import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "contracts/ops-alerts.example.jsonl"
SCHEMA = json.loads((ROOT / "contracts/ops-alerts.schema.json").read_text())
NAMESPACE = UUID(SCHEMA["properties"]["id"]["x-uuid5-namespace"])
Draft202012Validator.check_schema(SCHEMA)
VALIDATOR = Draft202012Validator(SCHEMA, format_checker=FormatChecker())
ZONE = ZoneInfo("America/Sao_Paulo")
UNITS = {u["merchantId"]: u for u in json.loads((ROOT / "fixtures/m5/units.json").read_text())}

type Alert = dict[str, Any]


def validate_alert(alert: Alert, *, detector: bool = False) -> None:
    if not VALIDATOR.is_valid(alert):
        raise ValueError("Estrutura de alerta inválida")
    if detector and (alert["state"] != "OPEN" or alert["version"] != 1):
        raise ValueError("Somente a fila altera estado e versão")
    unit = UNITS.get(alert["merchantId"])
    if not unit or unit["category"] != alert["category"]:
        raise ValueError("Unidade ou categoria inválida")
    first = datetime.fromisoformat(alert["firstDetectedAt"])
    day = first.astimezone(ZONE).date().isoformat()
    key = "|".join([alert["merchantId"], alert["category"], alert["signal"], day])
    if alert["episodeKey"] != key or alert["id"] != str(uuid5(NAMESPACE, key)):
        raise ValueError("Chave ou UUIDv5 inconsistente")
    e = alert["evidence"]
    if first > datetime.fromisoformat(alert["updatedAt"]) or (
        datetime.fromisoformat(e["windowStartUtc"]) >= datetime.fromisoformat(e["windowEndUtc"])
    ):
        raise ValueError("Ordem temporal inválida")
    if e["metric"] == "RATE" and not e["referenceSampleSize"] and e["referenceValue"] is not None:
        raise ValueError("Taxa de referência sem denominador")


def read_alerts(path: Path, *, detector: bool = False) -> list[Alert]:
    alerts = []
    ids = set()
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            try:
                alert = json.loads(line)
                validate_alert(alert, detector=detector)
                if alert["id"] in ids:
                    raise ValueError
            except ValueError:
                raise ValueError(f"Alerta inválido ou repetido na linha {number}") from None
            ids.add(alert["id"])
            alerts.append(alert)
    if not alerts:
        raise ValueError("Arquivo sem alertas")
    return alerts
