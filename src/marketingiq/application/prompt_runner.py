"""Run a versioned prompt (``marketingiq.prompts``) against the configured AI provider.

The prompt's system text and rules come from the prompt file; the caller supplies only data.
Every result carries the prompt ``ref`` so outputs can be traced to the exact prompt version.
Untrusted text (web pages, emails) must be passed inside the payload, never as rules.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from marketingiq.infrastructure.ai_config import AIFeature, resolve_ai_settings
from marketingiq.infrastructure.llm_clients import LLMError, build_llm_client, extract_json_object
from marketingiq.prompts import Prompt


class PromptRunError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PromptResult:
    data: dict[str, Any]
    prompt_ref: str
    model: str
    input_tokens: int | None
    output_tokens: int | None


class PromptRunner:
    def __init__(self, client=None, model: str = "") -> None:
        self.client = client
        self.model = model

    @classmethod
    def from_env(cls, feature: AIFeature = AIFeature.CAMPAIGN) -> PromptRunner:
        settings = resolve_ai_settings(feature)
        if not settings.configured or settings.provider is None:
            return cls(None)
        return cls(build_llm_client(settings), settings.model)

    @property
    def configured(self) -> bool:
        return self.client is not None

    def run(self, prompt: Prompt, payload: dict[str, Any], max_tokens: int = 1200) -> PromptResult:
        if self.client is None:
            raise PromptRunError("AI_NOT_CONFIGURED")
        body = json.dumps({"rules": list(prompt.rules), **payload}, ensure_ascii=False, default=str)
        try:
            response = self.client.complete(
                body, max_output_tokens=max_tokens, system=prompt.system
            )
        except LLMError as error:
            raise PromptRunError(error.category) from None
        try:
            data = extract_json_object(response.text)
        except (ValueError, TypeError, json.JSONDecodeError):
            raise PromptRunError("INVALID_PROVIDER_RESPONSE") from None
        if not isinstance(data, dict):
            raise PromptRunError("INVALID_PROVIDER_RESPONSE")
        return PromptResult(
            data,
            prompt.ref,
            getattr(self.client, "model", self.model),
            response.input_tokens,
            response.output_tokens,
        )
