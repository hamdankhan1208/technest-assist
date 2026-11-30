import pytest

import agent_orchestration


@pytest.mark.parametrize(
    ("message", "request_type"),
    [
        ("Is TN-LAP-0042 in stock?", "product"),
        ("What is the laptop price?", "product"),
        ("What is the warranty policy?", "company"),
        ("When can I return an opened item?", "company"),
        ("Check this tender requirement list", "tender"),
        ("Tell me a joke", "unsupported"),
    ],
)
def test_classify_request(message, request_type):
    classified, reason = agent_orchestration.classify_request(message)

    assert classified == request_type
    assert reason


def test_classify_request_rejects_empty_messages():
    with pytest.raises(ValueError, match="must not be empty"):
        agent_orchestration.classify_request("   ")


@pytest.mark.parametrize(
    ("request_type", "expected_route"),
    [
        ("product", "sql_agent"),
        ("company", "rag_agent"),
        ("tender", "tender_agent"),
        ("unsupported", "unsupported_agent"),
    ],
)
def test_supervisor_routes_each_request_type(request_type, expected_route):
    route = agent_orchestration.supervisor_route(
        {"message": "test", "request_type": request_type}
    )

    assert route == expected_route


def test_route_request_rejects_empty_message():
    with pytest.raises(ValueError, match="must not be empty"):
        agent_orchestration.route_request("")
