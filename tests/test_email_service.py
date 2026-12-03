from email import message_from_string

import pytest
import requests

import email_service


def test_normalize_mailpit_message_supports_api_address_objects():
    message = {
        "ID": "mail-123",
        "From": {"Address": "customer@example.com", "Name": "Customer"},
        "To": [{"Address": "support@technest.local", "Name": "Support"}],
        "Subject": "Laptop stock",
        "Text": "Is TN-LAP-0001 in stock?",
    }

    normalized = email_service.normalize_mailpit_message(message)

    assert normalized == {
        "id": "mail-123",
        "sender": "customer@example.com",
        "recipient": "support@technest.local",
        "subject": "Laptop stock",
        "body": "Is TN-LAP-0001 in stock?",
    }


def test_normalize_mailpit_message_rejects_missing_sender():
    with pytest.raises(email_service.EmailValidationError, match="Email address"):
        email_service.normalize_mailpit_message(
            {"To": "support@technest.local", "Text": "Question"}
        )


def test_localhost_sender_address_is_valid_for_mailpit():
    assert (
        email_service.validate_email_address("technest-assist@localhost")
        == "technest-assist@localhost"
    )


def test_fetch_mailpit_messages_normalizes_api_payload(monkeypatch):
    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "messages": [
                    {
                        "ID": "mail-1",
                        "From": {"Address": "customer@example.com"},
                        "To": [{"Address": "support@technest.local"}],
                        "Subject": "Warranty",
                        "Text": "How long is the warranty?",
                    }
                ]
            }

    calls = {}

    def fake_get(url, *, params, timeout):
        calls.update(url=url, params=params, timeout=timeout)
        return Response()

    monkeypatch.setattr(requests, "get", fake_get)

    messages = email_service.fetch_mailpit_messages(limit=5)

    assert calls == {
        "url": "http://localhost:8025/api/v1/messages",
        "params": {"limit": 5},
        "timeout": 10,
    }
    assert messages[0]["sender"] == "customer@example.com"


@pytest.mark.parametrize("limit", [0, 101, True, 1.5])
def test_fetch_mailpit_messages_rejects_invalid_limits(limit):
    with pytest.raises(ValueError, match="Email limit"):
        email_service.fetch_mailpit_messages(limit=limit)


def test_send_mailpit_email_requires_explicit_approval(monkeypatch):
    monkeypatch.setattr(email_service.smtplib, "SMTP", lambda *args, **kwargs: None)

    with pytest.raises(PermissionError, match="explicit approval"):
        email_service.send_mailpit_email(
            recipient="customer@example.com",
            subject="Stock answer",
            body="TN-LAP-0001 is in stock.",
            approved=False,
        )


def test_send_mailpit_email_uses_smtp_and_returns_delivery_record(monkeypatch):
    sent = {}

    class SMTP:
        def __init__(self, host, port, timeout):
            sent["server"] = (host, port, timeout)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc_value, traceback):
            return False

        def send_message(self, message):
            parsed = message_from_string(message.as_string())
            sent["message"] = parsed

    monkeypatch.setattr(email_service.smtplib, "SMTP", SMTP)
    monkeypatch.setenv("TECHNEST_MAILPIT_SMTP_HOST", "mailpit.test")
    monkeypatch.setenv("TECHNEST_MAILPIT_SMTP_PORT", "2525")
    monkeypatch.setenv("TECHNEST_MAIL_FROM", "assist@technest.local")

    delivery = email_service.send_mailpit_email(
        recipient="customer@example.com",
        subject="Stock answer",
        body="TN-LAP-0001 is in stock.",
        approved=True,
    )

    assert sent["server"] == ("mailpit.test", 2525, 10)
    assert sent["message"]["From"] == "assist@technest.local"
    assert sent["message"]["To"] == "customer@example.com"
    assert sent["message"]["Subject"] == "Stock answer"
    assert delivery == {
        "sender": "assist@technest.local",
        "recipient": "customer@example.com",
        "subject": "Stock answer",
        "status": "sent",
    }


def test_normalize_gmail_message_supports_plain_text_payload():
    import base64

    payload = "Is TN-LAP-0001 in stock?".encode("utf-8")
    message = {
        "id": "gmail-123",
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "From", "value": "Customer <customer@example.com>"},
                {"name": "To", "value": "Support <support@technest.local>"},
                {"name": "Subject", "value": "Laptop stock"},
            ],
            "parts": [
                {
                    "mimeType": "text/plain",
                    "body": {"data": base64.urlsafe_b64encode(payload).decode("ascii")},
                }
            ],
        },
    }

    assert email_service.normalize_gmail_message(message) == {
        "id": "gmail-123",
        "sender": "customer@example.com",
        "recipient": "support@technest.local",
        "subject": "Laptop stock",
        "body": "Is TN-LAP-0001 in stock?",
    }


def test_normalize_gmail_message_removes_cid_signature_and_disclaimer():
    import base64

    body = (
        "What is the warranty policy?\n\n"
        "[cid:signature-image]\n"
        "HAMDAN KHAN AI Trainee h@example.com www.example.com\n"
        "Disclaimer\nThe message is confidential."
    )
    payload = base64.urlsafe_b64encode(body.encode("utf-8")).decode("ascii")
    message = {
        "id": "gmail-signature",
        "payload": {
            "mimeType": "text/plain",
            "headers": [{"name": "From", "value": "customer@example.com"}],
            "body": {"data": payload},
        },
    }

    normalized = email_service.normalize_gmail_message(message)

    assert normalized["body"] == "What is the warranty policy?"


def test_normalize_gmail_message_extracts_text_from_html_without_images():
    import base64

    body = (
        "<html><body><p>What is the warranty policy?</p>"
        '<img src="cid:logo" alt="signature image">'
        "<div>Regards,<br>Customer Name</div>"
        "<div>Disclaimer: confidential information</div>"
        "<script>ignored()</script></body></html>"
    )
    payload = base64.urlsafe_b64encode(body.encode("utf-8")).decode("ascii")
    message = {
        "id": "gmail-html",
        "payload": {
            "mimeType": "text/html",
            "headers": [{"name": "From", "value": "customer@example.com"}],
            "body": {"data": payload},
        },
    }

    normalized = email_service.normalize_gmail_message(message)

    assert normalized["body"] == "What is the warranty policy?"


def test_normalize_gmail_message_finds_plain_text_in_nested_multipart():
    import base64

    body = "What is the warranty policy?"
    encoded_body = base64.urlsafe_b64encode(body.encode("utf-8")).decode("ascii")
    encoded_html = base64.urlsafe_b64encode(
        b"<p>Wrong HTML fallback content</p>"
    ).decode("ascii")
    message = {
        "id": "gmail-nested-mime",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [{"name": "From", "value": "customer@example.com"}],
            "parts": [
                {
                    "mimeType": "multipart/related",
                    "parts": [
                        {
                            "mimeType": "multipart/alternative",
                            "parts": [
                                {
                                    "mimeType": "text/html",
                                    "body": {"data": encoded_html},
                                },
                                {
                                    "mimeType": "text/plain",
                                    "body": {"data": encoded_body},
                                },
                            ],
                        },
                        {
                            "mimeType": "image/png",
                            "body": {"attachmentId": "not-text"},
                        },
                    ],
                }
            ],
        },
    }

    normalized = email_service.normalize_gmail_message(message)

    assert normalized["body"] == body


def test_normalize_gmail_message_allows_missing_to_header():
    message = {
        "id": "gmail-no-to",
        "payload": {
            "mimeType": "text/plain",
            "headers": [
                {"name": "From", "value": "Customer <customer@example.com>"},
                {"name": "Subject", "value": "Laptop stock"},
            ],
            "body": {},
        },
    }

    normalized = email_service.normalize_gmail_message(message)

    assert normalized["sender"] == "customer@example.com"
    assert normalized["recipient"] == ""


def test_normalize_gmail_message_uses_delivered_to_fallback():
    message = {
        "id": "gmail-delivered-to",
        "payload": {
            "mimeType": "text/plain",
            "headers": [
                {"name": "From", "value": "customer@example.com"},
                {"name": "Delivered-To", "value": "Support <support@technest.local>"},
                {"name": "Subject", "value": "Laptop stock"},
            ],
            "body": {},
        },
    }

    normalized = email_service.normalize_gmail_message(message)

    assert normalized["recipient"] == "support@technest.local"


def test_fetch_gmail_messages_normalizes_list_and_full_messages():
    class Request:
        def __init__(self, value):
            self.value = value

        def execute(self):
            return self.value

    class Messages:
        def list(self, **kwargs):
            assert kwargs == {
                "userId": "me",
                "maxResults": 5,
                "q": "in:inbox",
            }
            return Request({"messages": [{"id": "gmail-1"}]})

        def get(self, **kwargs):
            assert kwargs == {"userId": "me", "id": "gmail-1", "format": "full"}
            import base64

            body = base64.urlsafe_b64encode(b"What is the warranty?").decode("ascii")
            return Request(
                {
                    "id": "gmail-1",
                    "payload": {
                        "mimeType": "text/plain",
                        "headers": [
                            {"name": "From", "value": "customer@example.com"},
                            {"name": "To", "value": "support@technest.local"},
                            {"name": "Subject", "value": "Warranty"},
                        ],
                        "body": {"data": body},
                    },
                }
            )

    class Users:
        def messages(self):
            return Messages()

    class Gmail:
        def users(self):
            return Users()

    messages = email_service.fetch_gmail_messages(limit=5, service=Gmail())

    assert messages[0]["id"] == "gmail-1"
    assert messages[0]["sender"] == "customer@example.com"
    assert messages[0]["body"] == "What is the warranty?"


@pytest.mark.parametrize("limit", [0, 101, True, 1.5])
def test_fetch_gmail_messages_rejects_invalid_limits(limit):
    with pytest.raises(ValueError, match="Email limit"):
        email_service.fetch_gmail_messages(limit=limit)


def test_send_gmail_email_requires_explicit_approval():
    with pytest.raises(PermissionError, match="explicit approval"):
        email_service.send_gmail_email(
            recipient="customer@example.com",
            subject="Stock answer",
            body="TN-LAP-0001 is in stock.",
            approved=False,
        )


def test_send_gmail_email_sends_raw_message_and_returns_delivery(monkeypatch):
    sent = {}

    class Request:
        def execute(self):
            sent["executed"] = True
            return {"id": "gmail-sent-1"}

    class Messages:
        def send(self, **kwargs):
            sent.update(kwargs)
            return Request()

    class Users:
        def messages(self):
            return Messages()

    class Gmail:
        def users(self):
            return Users()

    monkeypatch.setenv("TECHNEST_GMAIL_FROM", "me")

    delivery = email_service.send_gmail_email(
        recipient="customer@example.com",
        subject="Stock answer",
        body="TN-LAP-0001 is in stock.",
        approved=True,
        service=Gmail(),
    )

    assert sent["userId"] == "me"
    assert isinstance(sent["body"]["raw"], str)
    assert sent["executed"] is True
    assert delivery == {
        "sender": "me",
        "recipient": "customer@example.com",
        "subject": "Stock answer",
        "status": "sent",
        "provider_message_id": "gmail-sent-1",
    }


def test_provider_dispatch_rejects_unknown_transport():
    with pytest.raises(ValueError, match="mailpit or gmail"):
        email_service.fetch_email_messages(provider="unknown")


def test_provider_dispatch_reaches_gmail(monkeypatch):
    expected = [{"id": "gmail-1", "sender": "customer@example.com"}]
    monkeypatch.setattr(
        email_service,
        "fetch_gmail_messages",
        lambda **kwargs: expected,
    )

    assert email_service.fetch_email_messages(provider="gmail", limit=3) == expected


def test_build_gmail_service_requires_a_credentials_file(monkeypatch, tmp_path):
    missing = tmp_path / "missing-credentials.json"
    missing_token = tmp_path / "missing-token.json"
    monkeypatch.setenv("TECHNEST_GMAIL_CREDENTIALS_FILE", str(missing))
    monkeypatch.setenv("TECHNEST_GMAIL_TOKEN_FILE", str(missing_token))

    with pytest.raises(email_service.EmailValidationError, match="credentials file"):
        email_service.build_gmail_service()


def test_send_mailpit_email_rejects_invalid_recipient_before_smtp(monkeypatch):
    monkeypatch.setattr(
        email_service.smtplib,
        "SMTP",
        lambda *args, **kwargs: pytest.fail("SMTP must not be opened"),
    )

    with pytest.raises(
        email_service.EmailValidationError, match="Invalid email address"
    ):
        email_service.send_mailpit_email(
            recipient="not-an-address",
            subject="Stock answer",
            body="Answer",
            approved=True,
        )
