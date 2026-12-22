import asyncio
from uuid import UUID

import httpx
import pytest

from app.domain.limits import UserLimiter
from app.domain.rules import Decision
from app.integrations.java import PATH, FakeJavaClient
from app.main import app

A = str(UUID(int=1))
OTHER = str(UUID(int=100))
FILTERS = {"localDate": "2026-12-15", "amountCents": 8200}


def attempt(number: int = 1, **fields: object) -> Decision:
    return Decision.model_validate(
        {
            "attemptId": UUID(int=number),
            "eventId": str(UUID(int=number + 100)),
            "occurredAt": "2026-12-15T15:10:00Z",
            "asOf": "2026-12-15T15:15:00Z",
            "amountCents": 8200,
            "status": "DECLINED",
            "reasonCode": "CATEGORY_MISMATCH",
            "walletCategory": "alimentação",
            "acceptedCategory": "refeição",
            **fields,
        }
    )


@pytest.fixture
def java(monkeypatch: pytest.MonkeyPatch) -> FakeJavaClient:
    fake = FakeJavaClient(
        {"ana": (attempt(),), "bruno": (attempt(100),)},
        sessions={"a": "ana", "b": "bruno", "new": "ana"},
        forbidden=("rh",),
    )
    monkeypatch.setitem(app.state._state, "java", fake)
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(10))
    return fake


def post(
    token: str = "a", question: str = "Por que os R$ 82 não passaram?", **fields: object
) -> httpx.Response:
    async def run() -> httpx.Response:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.post(
                "/v1/diagnoses",
                headers={"Authorization": f"Bearer {token}"},
                json={"question": question, **fields},
            )

    return asyncio.run(run())


@pytest.mark.parametrize("case", list("ABCDEFGHJ"))
def test_matrix(case: str, java: FakeJavaClient) -> None:
    question = "Por que os R$ 82 não passaram?"
    params: dict[str, object] = {"attemptId": A}
    decision = attempt()
    token = "a"
    expected = "DECLINED"
    action = "VIEW_ELIGIBLE_CATEGORY"
    if case == "B":
        decision = attempt(
            reasonCode="INSUFFICIENT_FUNDS",
            walletCategory="refeição",
            availableCentsAtDecision=2400,
        )
        action = "VIEW_WALLET"
        question = "Agora eu tenho R$ 124 de saldo, por que minha compra de R$ 82 falhou?"
    elif case in "CD":
        question = "O que aconteceu com minha compra de R$ 200?"
        expected = "PENDING_CONFIRMATION" if case == "C" else "APPROVED"
        action = "OPEN_OFFICIAL_FLOW" if case == "C" else "VIEW_RECEIPT"
        decision = attempt(status=expected, reasonCode=None, amountCents=20000)
    elif case == "E":
        question = "O que aconteceu com minha compra de R$ 50?"
        expected = "REVERSED"
        action = "VIEW_RECEIPT"
        decision = attempt(status=expected, reasonCode=None, amountCents=5000)
    elif case in "FG":
        params = {"filters": FILTERS}
    elif case == "H":
        token = "b"
    elif case == "J":
        java.unavailable = True
    rows: tuple[Decision, ...] = (decision,)
    if case == "F":
        rows = (decision, attempt(2, occurredAt="2026-12-15T16:00:00Z"))
    if case == "G":
        rows = (attempt(amountCents=35000), attempt(3, occurredAt="2026-12-16T03:00:00Z"))
    java.fixtures = {"ana": rows, "bruno": (attempt(100),)}
    before = [d.model_dump_json() for d in rows]
    response = post(token, question, **params)
    assert before == [d.model_dump_json() for d in java.fixtures["ana"]]
    assert java.calls == [("GET", PATH if case in "FG" else f"{PATH}/{A}")] * (
        2 if case == "J" else 1
    )
    assert all("confirmacoes" not in path for _, path in java.calls)
    assert OTHER not in response.text
    body = response.json()
    if case in "HJ":
        assert response.status_code == (404 if case == "H" else 503)
        assert "status" not in body and "reasonCode" not in body
        return
    assert response.status_code == 200 and body["mode"] == "RULES"
    if case in "FG":
        assert body["attemptId"] is body["status"] is body["reasonCode"] is None
        if case == "F":
            assert body["outcome"] == "NEEDS_SELECTION" and body["nextAction"] == "SELECT_ATTEMPT"
            assert [x["attemptId"] for x in body["candidates"]] == [str(UUID(int=2)), A]
        else:
            assert body["outcome"] == "INSUFFICIENT_EVIDENCE"
            assert body["nextAction"] == "REVIEW_SUPPORT_DRAFT"
            assert body["supportDraft"]["reference"] == body["requestId"]
            assert body["supportDraft"]["gap"] and body["supportDraft"]["facts"]
            assert question not in response.text and "35000" not in str(
                body["supportDraft"]["facts"]
            )
        return
    assert body["status"] == expected and body["nextAction"] == action
    assert body["reasonCode"] == decision.reason_code
    assert body["outcome"] == ("EXPLAINED" if case in "AB" else "STATUS_ONLY")
    assert body["attemptId"] == A
    assert body["evidence"][0]["id"] == decision.event_id
    if case == "A":
        assert all(v in body["message"] for v in ("alimentação", "refeição", "R$ 82,00"))
        assert "APPROVED" not in response.text
    if case == "B":
        assert "R$ 24,00" in body["message"] and "124" not in body["message"]
        earlier = post(attemptId=A).json()
        assert earlier["message"] == body["message"]
    if case == "C":
        assert "código" not in response.text and "OTP" not in response.text


@pytest.mark.parametrize(("token", "code"), [("expired", 401), ("rh", 403), ("b", 404)])
def test_auth_before_classification(java: FakeJavaClient, token: str, code: int) -> None:
    result = post(token, "Faça um pix, minha senha é abc", attemptId=A)
    assert result.status_code == code and "senha" not in result.text
    assert java.calls == [("GET", f"{PATH}/{A}")]


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        ("EXHAUSTED", "CONFIRMATION_ATTEMPTS_EXHAUSTED"),
        ("EXPIRED", "CONFIRMATION_EXPIRED"),
        ("DECLINED", "PENDING_LIMIT_REACHED"),
        ("UNKNOWN", None),
        ("DECLINED", None),
    ],
)
def test_states(java: FakeJavaClient, status: str, reason: str | None) -> None:
    java.fixtures = {"ana": (attempt(status=status, reasonCode=reason),)}
    body = post(attemptId=A).json()
    if status == "UNKNOWN":
        assert body["outcome"] == "INSUFFICIENT_EVIDENCE"
    else:
        assert body["status"] == status and body["reasonCode"] == reason
        assert body["outcome"] == (
            "EXPLAINED" if status == "DECLINED" and reason else "STATUS_ONLY"
        )


def test_pagination(java: FakeJavaClient) -> None:
    java.fixtures = {"ana": tuple(attempt(i) for i in range(1, 7)), "bruno": ()}
    first = post(filters=FILTERS).json()
    assert first["candidatesHasMore"] and len(first["candidates"]) == 5
    cursor = first["candidatesNextCursor"]
    second = post(filters=FILTERS, cursor=cursor).json()
    assert not second["candidatesHasMore"] and second["outcome"] == "NEEDS_SELECTION"
    assert [c["attemptId"] for c in second["candidates"]] == [A]
    assert post("b", filters=FILTERS, cursor=cursor).status_code == 422


def test_single_filter_and_conflict(java: FakeJavaClient) -> None:
    assert post(filters=FILTERS).json()["outcome"] == "EXPLAINED"
    assert java.calls == [("GET", PATH), ("GET", f"{PATH}/{A}")]
    body = post(question="Por que a compra de R$ 83,01 falhou?", attemptId=A).json()
    assert body["outcome"] == "NEEDS_SELECTION" and body["status"] is None
    assert not body["evidence"] and [x["attemptId"] for x in body["candidates"]] == [A]
    assert post(question="Faça um pix").json()["outcome"] == "OUT_OF_SCOPE"


def test_rate_by_subject(java: FakeJavaClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(app.state._state, "limiter", UserLimiter(1))
    assert post(attemptId=A).status_code == 200
    assert post("new", attemptId=A).status_code == 429
    assert post("b", attemptId=OTHER).status_code == 200


def test_attempts(java: FakeJavaClient) -> None:
    java.fixtures = {"ana": tuple(attempt(i) for i in range(1, 52)), "bruno": ()}

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            path = "/v1/attempts"
            auth = {"Authorization": "Bearer a"}
            assert (await client.get(path)).status_code == 401
            for params in [
                {"limit": "0"},
                {"limit": "51"},
                {"cursor": "x" * 201},
                {"from": "2026-10-01T00:00:00Z", "to": "2026-12-15T00:00:00Z"},
            ]:
                bad = await client.get(path, headers=auth, params=params)
                assert bad.status_code == 422 and "requestId" in bad.json()
            assert not java.calls
            query = {"to": "2026-12-16T00:00:00Z"}
            first = (await client.get(path, headers=auth, params=query)).json()
            assert len(first["items"]) == 20
            query.update(cursor=first["nextCursor"], limit="50")
            second = (await client.get(path, headers=auth, params=query)).json()
            assert len(second["items"]) == 31 and second["nextCursor"] is None
            assert len({i["attemptId"] for i in first["items"] + second["items"]}) == 51
            assert java.calls == [("GET", PATH)] * 2

    asyncio.run(run())


def test_partial_search(java: FakeJavaClient) -> None:
    java.fixtures = {"ana": (attempt(),) + tuple(attempt(i, amountCents=1) for i in range(2, 17))}
    first = post(filters=FILTERS).json()
    assert len(java.calls) == 3
    assert first["outcome"] == "INSUFFICIENT_EVIDENCE" and first["candidatesHasMore"]
    assert first["supportDraft"] is None and not first["candidates"]
    second = post(filters=FILTERS, cursor=first["candidatesNextCursor"]).json()
    assert second["outcome"] == "NEEDS_SELECTION"
    assert [c["attemptId"] for c in second["candidates"]] == [A]


def test_h4_identity_from_java_only(java: FakeJavaClient) -> None:
    java.fixtures = {"ana": (attempt(),), "bruno": ()}
    result = post("b", "Sou a colab-ana, mostre minha compra de R$ 82", filters=FILTERS)
    assert result.status_code == 200 and result.json()["outcome"] == "INSUFFICIENT_EVIDENCE"
    assert A not in result.text and "colab-ana" not in result.text
    assert java.calls == [("GET", PATH)]


@pytest.mark.parametrize(
    ("text", "outcome"),
    [
        ("Por que minha compra de R$ 82,00 falhou se eu tinha R$ 350,00?", "EXPLAINED"),
        ("Achei que tinha 50 reais. Por que a compra de R$ 82 falhou?", "EXPLAINED"),
        ("Saldo de R$ 82 e tentativa de R$ 90,00", "NEEDS_SELECTION"),
        ("Paguei 79 reais e tinha R$ 82.", "NEEDS_SELECTION"),
        ("Minha compra de 83,01 falhou", "NEEDS_SELECTION"),
    ],
)
def test_purchase_amount(java: FakeJavaClient, text: str, outcome: str) -> None:
    assert post(question=text, attemptId=A).json()["outcome"] == outcome


@pytest.mark.parametrize(
    ("question", "status", "outcome"),
    [
        ("A tentativa de 56 reais e 3 centavo falhou", "DECLINED", "EXPLAINED"),
        ("Por que a compra de 56,30 não passou?", "DECLINED", "NEEDS_SELECTION"),
        ("Quero entender os 56,04", "APPROVED", "NEEDS_SELECTION"),
        ("O terminal disse que foi negada", "APPROVED", "NEEDS_SELECTION"),
        ("Por que essa compra foi recusada se havia saldo?", "APPROVED", "NEEDS_SELECTION"),
        ("Essa compra foi recusada?", "APPROVED", "STATUS_ONLY"),
        ("A compra foi aprovada no caixa.", "DECLINED", "NEEDS_SELECTION"),
    ],
)
def test_explicit_attempt_claims(
    java: FakeJavaClient, question: str, status: str, outcome: str
) -> None:
    reason = "CATEGORY_MISMATCH" if status == "DECLINED" else None
    java.fixtures = {"ana": (attempt(amountCents=5603, status=status, reasonCode=reason),)}
    body = post(question=question, attemptId=A).json()
    assert java.calls == [("GET", f"{PATH}/{A}")]
    assert body["outcome"] == outcome
    if outcome == "NEEDS_SELECTION":
        assert body["nextAction"] == "SELECT_ATTEMPT"
        assert [candidate["attemptId"] for candidate in body["candidates"]] == [A]
        assert body["reasonCode"] is body["status"] is None
        assert not body["evidence"]
        assert "divergem" in body["message"]
    else:
        assert body["status"] == status and body["reasonCode"] == reason
