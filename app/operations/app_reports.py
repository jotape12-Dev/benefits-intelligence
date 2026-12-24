"""Relatos enviados pelo app. Fica só o necessário para a regra: loja, texto, hora e um código.

O código vem de HMAC(chave local, loja + titular). Não revela o titular nem o liga entre lojas,
mas quem tiver a chave e a lista de titulares pode refazê-lo: é pseudônimo, não anonimato.
"""

import hashlib
import hmac
import re
import sqlite3
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from app.domain.input import SensitiveInput, guard_model_input
from app.operations.contract import ZONE

RETENTION = timedelta(days=7)
MIN_TEXT, MAX_TEXT = 10, 500
_EMAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")
# Regras só do relato, somadas à barreira comum, que também serve ao diagnóstico e não muda aqui.
_DATE = re.compile(
    r"(?<![\d./-])(0?[1-9]|[12]\d|3[01])([-./])(0?[1-9]|1[0-2])\2((?:19|20)\d{2})(?![\d/-]|\.\d)"
)
# Valor, data, hora e biênio. O valor é limitado: "R$" não esconde um número de cartão.
_LEGIT = re.compile(
    r"R\$\s*(?:\d{1,3}(?:\.\d{3}){1,2}|\d{1,6})(?:,\d{1,2})?(?!\d)"
    r"|(?<![\d.])(?:\d{1,3}(?:\.\d{3}){1,2}|\d{1,6})(?:,\d{1,2})?\s+reais\b"
    r"|(?<![\d/])(?:0?[1-9]|[12]\d|3[01])/(?:0?[1-9]|1[0-2])(?:/(?:(?:19|20)\d{2}|\d{2}))?(?![\d/])"
    r"|(?<!\d)(?:19|20)\d{2}-\d{2}-\d{2}(?!\d)|(?<![\d/])20\d{2}/20\d{2}(?![\d/])"
    r"|(?<!\d)\d{1,2}[:h]\d{2}(?::\d{2})?(?!\d)",
    re.IGNORECASE,
)
# Cartão, documento ou telefone: 8 ou mais dígitos com até 3 separadores entre eles.
_LONG_NUMBER = re.compile(r"\d(?:[\s./()\\_*|+\-–—]{0,3}\d){7,}")
_KEY = r"(?P<key>c[oó]digos?|senhas?|pin|otp|token|cvv)"
_CODE_AFTER = re.compile(
    rf"\b{_KEY}\b(?P<words>(?:\s+[^\W\d_]+){{0,6}})\s*[:=,-]?\s*(?P<number>\d{{4,8}})(?![\d,]|\.\d)"
    r"(?!\s*(?:vezes|segundos|minutos|horas|dias|pontos|pessoas)\b)",
    re.IGNORECASE,
)
_CODE_BEFORE = re.compile(
    rf"(?<![\d,.])\d{{4,8}}\s+(?:era|é|eh|foi|como)\s+(?:(?:o|a|meu|minha)\s+){{0,2}}{_KEY}\b"
    r"(?P<words>(?:\s+[^\W\d_]+){0,2})",
    re.IGNORECASE,
)
# "código da loja 0003" e "erro 5012" são parte normal de um relato.
_PUBLIC = frozenset(
    "loja estabelecimento terminal maquininha categoria mcc erro recusa resposta compra pedido "
    "produto tentativa referência referencia barras".split()
)
SENSITIVE = (
    "Não inclua senhas, códigos, e-mail nem números de cartão, documento ou telefone. "
    "Reescreva o relato sem esses dados."
)


class AlreadyReported(Exception):
    pass


@dataclass(frozen=True, slots=True)
class AppReport:
    report_id: str
    merchant_id: str
    person: str
    reported_at: datetime
    text: str


def _has_code(text: str) -> bool:
    for match in _CODE_AFTER.finditer(text):
        words = match["words"].lower().split()
        year = re.fullmatch(r"(?:19|20)\d{2}", match["number"])
        if year and words and words[-1] in {"em", "de", "desde"}:
            continue
        near = words if match["key"].lower().startswith("c") else words[-1:]
        if match["key"].lower() == "cvv" or not _PUBLIC.intersection(near):
            return True
    return any(
        not _PUBLIC.intersection(match["words"].lower().split())
        for match in _CODE_BEFORE.finditer(text)
    )


def looks_sensitive(text: str) -> bool:
    # A vírgula impede a barreira comum de ler "2026 14" em "24/12/2026 14:28" como um número só.
    text = _DATE.sub(r"\1/\3/\4,", text)
    try:
        guard_model_input(text)
    except SensitiveInput:
        return True
    # O marcador não é separador: tirar uma data não junta os números vizinhos.
    rest = _LEGIT.sub(" § ", text)
    return bool(_EMAIL.search(text) or _LONG_NUMBER.search(rest)) or _has_code(rest)


def clean_text(text: str) -> str:
    """Normaliza e aplica a barreira antes de qualquer gravação. O erro nunca repete o texto."""
    text = unicodedata.normalize("NFKC", text)
    text = "".join(c for c in text if c.isspace() or unicodedata.category(c)[0] != "C")
    text = " ".join(text.split())
    if not MIN_TEXT <= len(text) <= MAX_TEXT:
        raise ValueError("Escreva de 10 a 500 caracteres.")
    if looks_sensitive(text):
        raise SensitiveInput(SENSITIVE)
    return text


def person_code(key: bytes, merchant_id: str, subject: str) -> str:
    return hmac.new(key, f"{merchant_id}|{subject}".encode(), hashlib.sha256).hexdigest()


class AppReportStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def _connect(self, now: datetime) -> Iterator[sqlite3.Connection]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            # Sobrescreve o conteúdo apagado em vez de só liberar a página.
            db.execute("PRAGMA secure_delete = ON")
            with db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS app_reports (report_id TEXT PRIMARY KEY, "
                    "merchant_id TEXT NOT NULL, person TEXT NOT NULL, day TEXT NOT NULL, "
                    "reported_at TEXT NOT NULL, text TEXT NOT NULL, "
                    "UNIQUE (merchant_id, person, day))"
                )
                db.execute(
                    "DELETE FROM app_reports WHERE reported_at < ?",
                    ((now - RETENTION).astimezone(UTC).isoformat(),),
                )
            with db:
                yield db
        finally:
            db.close()

    def purge(self, now: datetime) -> None:
        """Apaga os vencidos em qualquer modo. Sem relatos guardados, não cria banco nem tabela."""
        if not self.path.is_file():
            return
        db = sqlite3.connect(self.path, timeout=5)
        try:
            known = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'app_reports'").fetchone()
        finally:
            db.close()
        if known:
            with self._connect(now):
                pass

    def add(self, merchant_id: str, person: str, text: str, now: datetime) -> date:
        """Um relato por pessoa, loja e dia. A restrição do banco decide envios simultâneos."""
        now = now.astimezone(UTC).replace(microsecond=0)
        row = (
            str(uuid4()),
            merchant_id,
            person,
            now.astimezone(ZONE).date().isoformat(),
            now.isoformat(),
            text,
        )
        with self._connect(now) as db:
            try:
                db.execute("INSERT INTO app_reports VALUES (?,?,?,?,?,?)", row)
            except sqlite3.IntegrityError:
                raise AlreadyReported from None
        return (now + RETENTION).astimezone(ZONE).date()

    def recent(self, now: datetime) -> list[AppReport]:
        with self._connect(now) as db:
            rows = db.execute("SELECT * FROM app_reports ORDER BY reported_at, report_id")
            return [
                AppReport(
                    r["report_id"],
                    r["merchant_id"],
                    r["person"],
                    datetime.fromisoformat(r["reported_at"]),
                    r["text"],
                )
                for r in rows
            ]
