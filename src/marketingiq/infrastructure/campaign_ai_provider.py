from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from typing import Any

import httpx

from marketingiq.domain.campaign_ai import (
    CampaignAIProviderError,
    CampaignAIRequest,
    CampaignAIResult,
)
from marketingiq.infrastructure.ai_config import (
    DEFAULT_MODELS,
    AIFeature,
    AIProviderName,
    AIProviderSettings,
    resolve_ai_settings,
)
from marketingiq.infrastructure.llm_clients import (
    OPENAI_RESPONSES_URL,
    LLMError,
    build_llm_client,
    extract_json_object,
)
from marketingiq.prompts import load_prompt

_PROMPT = load_prompt("campaign-email")
VARIANTS = ("V1", "V2", "V3", "V4")
_VARIANT_RULE = re.compile(r"^V[1-9]:")
PROMPT_VERSION = _PROMPT.ref
DEFAULT_MODEL = DEFAULT_MODELS[(AIFeature.CAMPAIGN, AIProviderName.OPENAI)]
RESPONSES_URL = OPENAI_RESPONSES_URL
MAX_OUTPUT_TOKENS = 900


class LLMCampaignAIProvider:
    """Grounded campaign drafting on whichever provider the settings select."""

    def __init__(self, settings: AIProviderSettings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self.key = settings.provider_label.upper()
        self.model = settings.model
        self._client = build_llm_client(settings, client) if settings.provider else None

    @property
    def configured(self) -> bool:
        return self.settings.configured

    def generate(self, request: CampaignAIRequest) -> CampaignAIResult:
        if self._client is None or not self.configured:
            raise CampaignAIProviderError("NOT_CONFIGURED")
        try:
            response = self._client.complete(
                _prompt(request), max_output_tokens=MAX_OUTPUT_TOKENS, system=_PROMPT.system
            )
        except LLMError as error:
            raise CampaignAIProviderError(error.category) from None
        try:
            parsed = extract_json_object(response.text)
            subject = str(parsed["subject"]).strip()
            body = str(parsed["body"]).strip()
            used_fact_keys = tuple(sorted({str(x) for x in parsed.get("used_fact_keys", [])}))
        except (ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
            raise CampaignAIProviderError("INVALID_PROVIDER_RESPONSE") from None
        return CampaignAIResult(
            subject=subject,
            body=body,
            used_fact_keys=used_fact_keys,
            model=self.model,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
        )

    def status(self) -> dict[str, Any]:
        return {
            "provider_key": self.key,
            "provider": self.settings.provider_label,
            "configured": self.configured,
            "model": self.model,
            "prompt_version": PROMPT_VERSION,
            "configuration_error": self.settings.error,
        }


class OpenAICampaignAIProvider(LLMCampaignAIProvider):
    """Backwards-compatible OpenAI-only constructor (reads OPENAI_API_KEY / CAMPAIGN_AI_MODEL)."""

    def __init__(self, client: httpx.Client | None = None) -> None:
        env = dict(os.environ)
        env["CAMPAIGN_AI_PROVIDER"] = AIProviderName.OPENAI.value
        super().__init__(resolve_ai_settings(AIFeature.CAMPAIGN, env), client)


def build_campaign_ai_provider(
    env: Mapping[str, str] | None = None, client: httpx.Client | None = None
) -> LLMCampaignAIProvider:
    return LLMCampaignAIProvider(resolve_ai_settings(AIFeature.CAMPAIGN, env), client)


def request_fingerprint(request: CampaignAIRequest) -> str:
    safe = {
        "company_name": request.company_name,
        "buyer_role": request.buyer_role,
        "product_name": request.product_name,
        "value_proposition": request.value_proposition,
        "call_to_action": request.call_to_action,
        "language": request.language,
        "facts": [(fact.fact_key, fact.value) for fact in request.grounding_facts],
        "signals": [(fact.fact_key, fact.value) for fact in request.buying_signals],
        "segment_angle": request.segment_angle,
        "calendar_note": request.calendar_note,
        "sender": [request.sender_name, request.sender_title, request.sender_company],
        "capabilities": list(request.product_capabilities),
        "variant": request.variant,
        "proof_points": list(request.proof_points),
    }
    if request.reviewer_rules:  # only when there are some, so older fingerprints stay stable
        safe["reviewer_rules"] = list(request.reviewer_rules)
    return hashlib.sha256(
        json.dumps(safe, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


def _prompt(request: CampaignAIRequest) -> str:
    facts = [{"key": fact.fact_key, "value": fact.value} for fact in request.grounding_facts]
    signals = [{"key": fact.fact_key, "quote": fact.value} for fact in request.buying_signals]
    variant = request.variant if request.variant in VARIANTS else "V1"
    rules = [
        rule
        for rule in _PROMPT.rules
        if not _VARIANT_RULE.match(rule) or rule.startswith(f"{variant}:")
    ]
    instructions = {
        "task": "Draft a first B2B email to this person using only the supplied data.",
        "variant": variant,
        "rules": rules,
        "recipient_first_name": request.recipient_first_name or "there",
        "buyer_role": request.buyer_role,
        "company_name": request.company_name,
        "product_name": request.product_name,
        "product_value_proposition": request.value_proposition,
        "product_capabilities": list(request.product_capabilities),
        "sender_name": request.sender_name,
        "sender_title": request.sender_title,
        "sender_company": request.sender_company,
        "segment_angle": request.segment_angle,
        "call_to_action": request.call_to_action,
        "language_name": request.language_name,
        "calendar_note": request.calendar_note,
        "approved_facts": facts,
        "buying_signals": signals,
        "proof_points": [
            {"key": f"proof:{index}", "text": text}
            for index, text in enumerate(request.proof_points, start=1)
        ],
        "reviewer_rules": list(request.reviewer_rules),
    }
    return json.dumps(instructions, ensure_ascii=False, separators=(",", ":"))
