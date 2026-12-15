from uuid import uuid4

import pytest

from app.operations.contract import EXAMPLES, read_alerts, validate_alert


def test_examples() -> None:
    rows = read_alerts(EXAMPLES)
    assert len(rows) == 4
    assert {r["displayStatus"] for r in rows} == {
        "RECENT_ACTIVITY",
        "UNDER_VERIFICATION",
        "INSUFFICIENT_DATA",
    }
    validate_alert(rows[0], detector=True)
    with pytest.raises(ValueError):
        validate_alert(rows[2], detector=True)
    changes: list[dict[str, object]] = [
        {"id": str(uuid4())},
        {"episodeKey": "x"},
        {"firstDetectedAt": "2026-12-13T01:00:00Z"},
        {"ownerId": "forbidden"},
        {"detectorVersion": ""},
        {"sampleSize": 0},
    ]
    for change in changes:
        with pytest.raises(ValueError):
            validate_alert({**rows[0], **change})
