import asyncio

import pytest

from app.domain.limits import (
    JavaFailure,
    ReadBudget,
    ReadLimitExceeded,
    UserLimiter,
    within_deadline,
)


def test_window() -> None:
    now = 0.0
    limiter = UserLimiter(2, lambda: now)
    assert limiter.allow("a")
    now = 59.9
    assert limiter.allow("a")
    assert not limiter.allow("a")
    assert limiter.allow("b")
    now = 60
    assert limiter.allow("a")
    assert not limiter.allow("a")


@pytest.mark.parametrize("code", [401, 403, 404, 409, 422, 429, 502, 503, 504])
def test_retry_policy(code: int) -> None:
    budget = ReadBudget()

    async def fail() -> None:
        raise JavaFailure(code)

    with pytest.raises(JavaFailure) as exc:
        asyncio.run(budget.read(fail))
    assert exc.value.status == code
    assert budget.used == (2 if code in {502, 503, 504} else 1)


def test_shared_retry_and_ceiling() -> None:
    async def task(budget: ReadBudget) -> None:
        async def read() -> int:
            if budget.used != 2:
                raise ConnectionError
            return 42

        assert await budget.read(read) == 42
        with pytest.raises(ConnectionError):
            await budget.read(read)
        with pytest.raises(ReadLimitExceeded):
            await budget.read(read)
        assert budget.used == 3

    asyncio.run(within_deadline(task))


def test_total_timeout() -> None:
    async def slow(budget: ReadBudget) -> None:
        await budget.read(lambda: asyncio.sleep(0))
        await asyncio.Event().wait()

    with pytest.raises(TimeoutError):
        asyncio.run(within_deadline(slow, timeout_ms=10))


def test_deadline_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    original = asyncio.timeout
    durations: list[float] = []

    def capture(delay: float) -> asyncio.Timeout:
        durations.append(delay)
        return original(delay)

    async def operation(budget: ReadBudget) -> int:
        return budget.used

    monkeypatch.setattr(asyncio, "timeout", capture)
    assert asyncio.run(within_deadline(operation)) == 0
    assert asyncio.run(within_deadline(operation, 9000)) == 0
    assert durations == [8.0, 8.0]
