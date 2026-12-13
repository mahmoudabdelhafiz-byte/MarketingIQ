"""Kapso: WhatsApp Cloud API proxy (send messages and templates, register webhooks).

Docs: https://docs.kapso.ai. Authentication is the project API key in ``X-API-Key``.
Webhooks are signed with HMAC-SHA256 of the raw body in ``X-Webhook-Signature`` (hex).
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any

import httpx

API_BASE = "https://api.kapso.ai"
WHATSAPP_BASE = API_BASE + "/meta/whatsapp/v24.0"
WEBHOOK_EVENTS = [
    "whatsapp.message.received",
    "whatsapp.message.sent",
    "whatsapp.message.delivered",
    "whatsapp.message.read",
    "whatsapp.message.failed",
]


class KapsoError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail[:300]


def verify_signature(raw_body: bytes, signature: str | None, secret: str) -> bool:
    if not signature or not secret:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    given = signature.strip()
    if given.lower().startswith("sha256="):
        given = given[7:]
    return hmac.compare_digest(expected, given.lower())


def digits(phone: str | None) -> str:
    """WhatsApp IDs are the number with country code and no + or spaces."""
    return "".join(ch for ch in (phone or "") if ch.isdigit())


class KapsoClient:
    def __init__(self, api_key: str, client: httpx.Client | None = None) -> None:
        self.api_key = api_key
        self._client = client

    def _request(self, method: str, url: str, body: dict[str, Any]) -> dict[str, Any]:
        headers = {"X-API-Key": self.api_key, "Content-Type": "application/json"}
        try:
            if self._client is not None:
                response = self._client.request(method, url, json=body, headers=headers, timeout=30)
            else:
                response = httpx.request(method, url, json=body, headers=headers, timeout=30)
        except httpx.HTTPError as error:
            raise KapsoError("WHATSAPP_UNREACHABLE", str(error)) from None
        if response.status_code in (401, 403):
            raise KapsoError("WHATSAPP_KEY_REJECTED", response.text)
        if response.status_code == 429:
            raise KapsoError("WHATSAPP_RATE_LIMITED", response.text)
        if response.status_code >= 400:
            text = response.text
            if "131047" in text or "re-engagement" in text.lower():
                raise KapsoError("WHATSAPP_WINDOW_CLOSED", text)
            if "132001" in text or ("template" in text.lower() and "not exist" in text.lower()):
                raise KapsoError("WHATSAPP_TEMPLATE_NOT_FOUND", text)
            raise KapsoError("WHATSAPP_SEND_FAILED", text)
        try:
            data = response.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _wamid(data: dict[str, Any]) -> str | None:
        messages = data.get("messages")
        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
            return str(messages[0].get("id") or "") or None
        return None

    def send_text(self, phone_number_id: str, to: str, body: str) -> str | None:
        data = self._request(
            "POST",
            f"{WHATSAPP_BASE}/{phone_number_id}/messages",
            {
                "messaging_product": "whatsapp",
                "to": digits(to),
                "type": "text",
                "text": {"body": body, "preview_url": True},
            },
        )
        return self._wamid(data)

    def send_template(
        self,
        phone_number_id: str,
        to: str,
        name: str,
        language: str,
        parameters: list[str] | None = None,
    ) -> str | None:
        template: dict[str, Any] = {"name": name, "language": {"code": language}}
        if parameters:
            template["components"] = [
                {
                    "type": "body",
                    "parameters": [{"type": "text", "text": p[:1000]} for p in parameters],
                }
            ]
        data = self._request(
            "POST",
            f"{WHATSAPP_BASE}/{phone_number_id}/messages",
            {
                "messaging_product": "whatsapp",
                "to": digits(to),
                "type": "template",
                "template": template,
            },
        )
        return self._wamid(data)

    def register_webhook(self, phone_number_id: str, url: str, secret: str) -> None:
        self._request(
            "POST",
            f"{API_BASE}/platform/v1/whatsapp/phone_numbers/{phone_number_id}/webhooks",
            {
                "whatsapp_webhook": {
                    "kind": "kapso",
                    "url": url,
                    "events": WEBHOOK_EVENTS,
                    "secret_key": secret,
                }
            },
        )


def parse_events(event: str | None, payload: Any) -> list[dict[str, Any]]:
    """Normalize a Kapso webhook body (single or batched) into simple message records."""
    items = payload.get("data") if isinstance(payload, dict) and payload.get("batch") else None
    entries = items if isinstance(items, list) else [payload]
    kind = (event or (payload.get("type") if isinstance(payload, dict) else "") or "").strip()
    out = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        message = entry.get("message") or {}
        conversation = entry.get("conversation") or {}
        if not isinstance(message, dict):
            continue
        kapso = message.get("kapso") or {}
        text_part = message.get("text")
        text = text_part.get("body") if isinstance(text_part, dict) else None
        out.append(
            {
                "event": kind,
                "wamid": str(message.get("id") or "") or None,
                "type": str(message.get("type") or "text")[:20],
                "from": digits(message.get("from") or conversation.get("phone_number")),
                "to": digits(message.get("to") or conversation.get("phone_number")),
                "body": str(text or kapso.get("content") or "")[:4000],
                "timestamp": message.get("timestamp"),
                "direction": str(kapso.get("direction") or "").lower(),
                "status": str(kapso.get("status") or "").lower(),
                "contact_name": conversation.get("contact_name"),
                "phone_number_id": str(
                    entry.get("phone_number_id") or conversation.get("phone_number_id") or ""
                ),
            }
        )
    return out
