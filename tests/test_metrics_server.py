from fastapi.testclient import TestClient

from metrics_server import app

client = TestClient(app)


def test_metrics_health_endpoint():
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_metrics_record_and_prometheus_endpoint():
    response = client.post(
        "/record",
        content="request_type=product&outcome=pending_review",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "recorded"}

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "technest_requests_total" in metrics.text


def test_metrics_record_review_decision():
    response = client.post(
        "/record",
        content="kind=review&decision=approved",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "recorded"}
    assert "technest_review_decisions_total" in client.get("/metrics").text
