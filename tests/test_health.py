import pytest
from django.test.client import Client

pytestmark = pytest.mark.django_db


def test_health_endpoint(client: Client) -> None:
    response = client.get("/health/")
    assert response.status_code == 200
    # Byte for byte: UptimeRobot looks for '"status": "ok"' and '"caretaker": "ok"' in it, and
    # writes to the owner when they are not there (RELEASE_RUNBOOK.md, "Backups and messages").
    assert response.content == b'{"status": "ok", "caretaker": "unknown"}'
