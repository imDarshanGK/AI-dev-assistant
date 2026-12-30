import pytest
from app import main as app_main
from app.routers import debugging
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    ("issues", "counts", "summary"),
    [
        ([], (0, 0, 0), "✅ No issues detected!"),
        (
            [{"severity": s} for s in ("error", "warning", "error", "info")],
            (2, 1, 1),
            "Found 4 issue(s): 2 error(s), 1 warning(s), 1 info.",
        ),
        ([{}], (0, 0, 0), "Found 1 issue(s): 0 error(s), 0 warning(s), 0 info."),
    ],
)
def test_debugging_report(
    monkeypatch: pytest.MonkeyPatch,
    issues: list[dict],
    counts: tuple[int, ...],
    summary: str,
) -> None:
    """Preserve all seven response fields when sharing the report builder."""
    monkeypatch.setattr(debugging, "run_bug_detection", lambda code, lang: issues)
    response = TestClient(app_main.app).post(
        "/debugging/", json={"code": "x = 1", "language": "python"}
    )
    assert response.status_code == 200
    assert response.json() == {
        "issues": issues,
        "summary": summary,
        "clean": not issues,
        "error_count": counts[0],
        "warning_count": counts[1],
        "info_count": counts[2],
        "code": "x = 1",
    }
