"""Mailpit-first email intake and approved outbound delivery adapters."""

from __future__ import annotations

import os
import smtplib
import base64
import re
from email.message import EmailMessage
from html.parser import HTMLParser
from typing import Any

import requests

_EMAIL_FOOTER_START = re.compile(
    r"(?im)^[ \t]*(?:--[ \t]*$|"
    r"\[?cid:[^\]\r\n]*\]?[ \t]*$|"
    r"the information contained in this communication\b|"
    r"this (?:email|message)(?: and any files transmitted with it)? "
    r"(?:contains|may contain|is|are) confidential\b|"
    r"confidentiality notice\b|disclaimer\b|"
    r"if you are not the (?:intended )?recipient\b|"
    r"(?:best|kind regards|regards|thanks|thank you|sincerely|cheers)[,!]?[ \t]*$|"
    r"on .+ wrote:[ \t]*$|>[ \t]?.*$|(?:from|sent|to|subject):[ \t]*.+$)"
)


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored_tags: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "head"}:
            self.ignored_tags.append(tag)
        elif not self.ignored_tags and tag in {
            "br",
            "div",
            "li",
            "p",
            "td",
            "th",
            "tr",
            "h1",
            "h2",
            "h3",
        }:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.ignored_tags:
            if tag == self.ignored_tags[-1]:
                self.ignored_tags.pop()
        elif tag in {"div", "li", "p", "td", "th", "tr", "h1", "h2", "h3"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.ignored_tags:
            self.parts.append(data)


def _clean_email_body(body: str) -> str:
    """Keep the message text before a recognizable signature or mail footer."""

    content = body.strip()
    footer = _EMAIL_FOOTER_START.search(content)
    if footer:
        content = content[: footer.start()].strip()
    return content


class EmailValidationError(ValueError):
    """Raised when an email message or address is invalid."""


def _required_text(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise EmailValidationError(f"{field} must not be empty.")
    return value.strip()


def validate_email_address(address: str) -> str:
    """Apply a minimal address check before SMTP or Mailpit use."""

    value = _required_text(address, "Email address")
    if "," in value or "\r" in value or "\n" in value or "@" not in value:
        raise EmailValidationError("Invalid email address.")
    local, domain = value.rsplit("@", 1)
    if not local or not domain:
        raise EmailValidationError("Invalid email address.")
    return value


def normalize_mailpit_message(message: dict[str, Any]) -> dict[str, str]:
    """Normalize a Mailpit message list record into a bounded request envelope."""

    if not isinstance(message, dict):
        raise EmailValidationError("Mailpit message must be an object.")

    sender = message.get("From") or message.get("from") or ""
    recipients = message.get("To") or message.get("to") or ""
    subject = message.get("Subject") or message.get("subject") or ""
    body = (
        message.get("Text")
        or message.get("text")
        or message.get("body")
        or message.get("Snippet")
        or message.get("snippet")
        or ""
    )

    sender_value = sender
    if isinstance(sender, dict):
        sender_value = sender.get("Address") or sender.get("address") or ""
    recipient_value = recipients
    if isinstance(recipients, list):
        recipient_value = ",".join(
            (
                item.get("Address") or item.get("address") or ""
                if isinstance(item, dict)
                else str(item)
            )
            for item in recipients
        )

    return {
        "id": str(message.get("ID") or message.get("id") or "").strip(),
        "sender": validate_email_address(str(sender_value).strip()),
        "recipient": _required_text(str(recipient_value).strip(), "Recipient"),
        "subject": str(subject).strip(),
        "body": _clean_email_body(str(body)),
    }


def fetch_mailpit_messages(*, limit: int = 20) -> list[dict[str, str]]:
    """Fetch and normalize recent messages from the local Mailpit API."""

    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or limit < 1
        or limit > 100
    ):
        raise ValueError("Email limit must be an integer between 1 and 100.")

    base_url = os.getenv("TECHNEST_MAILPIT_API_URL", "http://localhost:8025").rstrip(
        "/"
    )
    response = requests.get(
        f"{base_url}/api/v1/messages", params={"limit": limit}, timeout=10
    )
    response.raise_for_status()
    payload = response.json()
    messages = payload.get("messages") if isinstance(payload, dict) else payload
    if not isinstance(messages, list):
        raise RuntimeError("Mailpit returned an unexpected message-list response.")
    return [normalize_mailpit_message(message) for message in messages]


def build_gmail_service():
    """Build an authenticated Gmail API client from local OAuth files."""

    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as error:
        raise RuntimeError("Gmail dependencies are not installed.") from error

    credentials_path = os.getenv("TECHNEST_GMAIL_CREDENTIALS_FILE", "credentials.json")
    token_path = os.getenv("TECHNEST_GMAIL_TOKEN_FILE", "token.json")
    scopes = ["https://www.googleapis.com/auth/gmail.modify"]

    credentials = None
    if os.path.isfile(token_path):
        credentials = Credentials.from_authorized_user_file(token_path, scopes)

    if not credentials or not credentials.valid:
        if credentials and credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
        else:
            if not os.path.isfile(credentials_path):
                raise EmailValidationError(
                    "Gmail credentials file not found; set TECHNEST_GMAIL_CREDENTIALS_FILE."
                )
            flow = InstalledAppFlow.from_client_secrets_file(credentials_path, scopes)
            credentials = flow.run_local_server(port=0)

        with open(token_path, "w", encoding="utf-8") as token_file:
            token_file.write(credentials.to_json())

    return build("gmail", "v1", credentials=credentials)


def _gmail_header(headers: list[dict[str, str]], name: str) -> str:
    wanted = name.casefold()
    for header in headers:
        if str(header.get("name", "")).casefold() == wanted:
            return str(header.get("value", "")).strip()
    return ""


def _gmail_address(value: str) -> str:
    """Extract the first plain email address from a Gmail header value."""

    first = str(value).split(",", 1)[0].strip()
    if "<" in first and ">" in first:
        first = first.rsplit("<", 1)[-1].split(">", 1)[0]
    return first.strip()


def _gmail_find_mime_payload(
    payload: dict[str, Any], mime_type: str
) -> dict[str, Any] | None:
    if str(payload.get("mimeType", "")).casefold() == mime_type:
        return payload

    for part in payload.get("parts") or []:
        found = _gmail_find_mime_payload(part, mime_type)
        if found is not None:
            return found
    return None


def _gmail_decode_text_payload(payload: dict[str, Any], mime_type: str) -> str:
    body = payload.get("body") or {}
    data = body.get("data")
    if not isinstance(data, str):
        return ""

    decoded = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode(
        "utf-8", errors="replace"
    )
    if mime_type == "text/html":
        parser = _HTMLTextExtractor()
        parser.feed(decoded)
        decoded = "".join(parser.parts)
    return _clean_email_body(decoded)


def _gmail_text_payload(payload: dict[str, Any]) -> str:
    for mime_type in ("text/plain", "text/html"):
        text_payload = _gmail_find_mime_payload(payload, mime_type)
        if text_payload is not None:
            text = _gmail_decode_text_payload(text_payload, mime_type)
            if text:
                return text
    return ""


def normalize_gmail_message(message: dict[str, Any]) -> dict[str, str]:
    """Normalize a Gmail users.messages.get payload to the shared envelope."""

    if not isinstance(message, dict):
        raise EmailValidationError("Gmail message must be an object.")

    payload = message.get("payload") or {}
    headers = payload.get("headers") or []
    message_id = str(message.get("id") or "").strip()
    sender = _gmail_header(headers, "From")
    recipient = (
        _gmail_header(headers, "To")
        or _gmail_header(headers, "Delivered-To")
        or _gmail_header(headers, "Envelope-To")
        or _gmail_header(headers, "X-Original-To")
    )
    subject = _gmail_header(headers, "Subject")

    sender_address = _gmail_address(sender)
    recipient_address = _gmail_address(recipient)

    return {
        "id": message_id,
        "sender": validate_email_address(sender_address),
        "recipient": recipient_address,
        "subject": subject,
        "body": _clean_email_body(_gmail_text_payload(payload)),
    }


def fetch_gmail_messages(
    *, limit: int = 20, service: Any = None
) -> list[dict[str, str]]:
    """Fetch and normalize recent Gmail inbox messages."""

    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or limit < 1
        or limit > 100
    ):
        raise ValueError("Email limit must be an integer between 1 and 100.")

    gmail = service or build_gmail_service()
    query = os.getenv("TECHNEST_GMAIL_QUERY", "in:inbox")
    listed = (
        gmail.users().messages().list(userId="me", maxResults=limit, q=query).execute()
    )
    refs = listed.get("messages") or []

    messages = []
    for ref in refs:
        message_id = ref.get("id")
        if not message_id:
            continue
        message = (
            gmail.users()
            .messages()
            .get(userId="me", id=message_id, format="full")
            .execute()
        )
        messages.append(normalize_gmail_message(message))
    return messages


def send_gmail_email(
    *,
    recipient: str,
    subject: str,
    body: str,
    approved: bool,
    service: Any = None,
) -> dict[str, str]:
    """Send a text email through Gmail only after explicit approval."""

    if approved is not True:
        raise PermissionError("Email delivery requires explicit approval.")

    recipient_address = validate_email_address(recipient)
    subject_value = _required_text(subject, "Subject")
    body_value = _required_text(body, "Email body")
    sender_address = os.getenv("TECHNEST_GMAIL_FROM", "me")

    message = EmailMessage()
    message["To"] = recipient_address
    message["Subject"] = subject_value
    message.set_content(body_value)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")

    gmail = service or build_gmail_service()
    sent = gmail.users().messages().send(userId="me", body={"raw": raw}).execute()

    return {
        "sender": sender_address,
        "recipient": recipient_address,
        "subject": subject_value,
        "status": "sent",
        "provider_message_id": str(sent.get("id") or "").strip(),
    }


def fetch_email_messages(
    *, provider: str = "mailpit", limit: int = 20, gmail_service: Any = None
) -> list[dict[str, str]]:
    """Fetch normalized messages through the selected email provider."""

    if provider == "mailpit":
        return fetch_mailpit_messages(limit=limit)
    if provider == "gmail":
        return fetch_gmail_messages(limit=limit, service=gmail_service)
    raise ValueError("Email provider must be mailpit or gmail.")


def send_email(
    *,
    provider: str,
    recipient: str,
    subject: str,
    body: str,
    approved: bool,
    gmail_service: Any = None,
) -> dict[str, str]:
    """Send normalized text through the selected provider behind one approval gate."""

    if provider == "mailpit":
        return send_mailpit_email(
            recipient=recipient,
            subject=subject,
            body=body,
            approved=approved,
        )
    if provider == "gmail":
        return send_gmail_email(
            recipient=recipient,
            subject=subject,
            body=body,
            approved=approved,
            service=gmail_service,
        )
    raise ValueError("Email provider must be mailpit or gmail.")


def send_mailpit_email(
    *,
    recipient: str,
    subject: str,
    body: str,
    approved: bool,
) -> dict[str, str]:
    """Send a text email through Mailpit only after an explicit approval gate."""

    if approved is not True:
        raise PermissionError("Email delivery requires explicit approval.")

    recipient_address = validate_email_address(recipient)
    subject_value = _required_text(subject, "Subject")
    body_value = _required_text(body, "Email body")

    sender_address = os.getenv("TECHNEST_MAIL_FROM", "technest-assist@localhost")
    validate_email_address(sender_address)
    smtp_host = os.getenv("TECHNEST_MAILPIT_SMTP_HOST", "localhost")
    smtp_port = int(os.getenv("TECHNEST_MAILPIT_SMTP_PORT", "1025"))

    message = EmailMessage()
    message["From"] = sender_address
    message["To"] = recipient_address
    message["Subject"] = subject_value
    message.set_content(body_value)

    with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as smtp:
        smtp.send_message(message)

    return {
        "sender": sender_address,
        "recipient": recipient_address,
        "subject": subject_value,
        "status": "sent",
    }
