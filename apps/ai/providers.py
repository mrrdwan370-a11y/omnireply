"""LLM provider abstraction. Add a provider by subclassing LLMProvider and registering it."""
import json
import logging

import requests
from django.conf import settings

from apps.channels.crypto import decrypt

log = logging.getLogger(__name__)


class LLMError(Exception):
    pass


class LLMProvider:
    name = "base"

    def chat(self, messages, json_mode=False, max_tokens=700):
        raise NotImplementedError

    @property
    def label(self):
        return self.name


class OpenAICompatible(LLMProvider):
    """Any OpenAI-compatible /chat/completions endpoint (OpenAI, OpenRouter, Groq, vLLM, LM Studio, ...)."""

    def __init__(self, base_url, api_key, model):
        self.base_url, self.api_key, self.model = base_url.rstrip("/"), api_key, model
        self.name = "openai_compatible"

    @property
    def label(self):
        host = self.base_url.split("//")[-1].split("/")[0]
        return f"{host} / {self.model}"

    def chat(self, messages, json_mode=False, max_tokens=700):
        body = {"model": self.model, "messages": messages, "temperature": 0.3, "max_tokens": max_tokens}
        try:
            r = requests.post(self.base_url + "/chat/completions", json=body, timeout=settings.AI_TIMEOUT,
                              headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                                       "HTTP-Referer": settings.PUBLIC_BASE_URL, "X-Title": "OmniReply AI"})
        except requests.RequestException as e:
            raise LLMError(f"network: {e}")
        if not r.ok:
            raise LLMError(f"HTTP {r.status_code}: {r.text[:200]}")
        try:
            return r.json()["choices"][0]["message"]["content"] or ""
        except Exception:
            raise LLMError("unexpected response shape")


class Ollama(LLMProvider):
    name = "ollama"

    def __init__(self, url, model):
        self.url, self.model = url.rstrip("/"), model

    @property
    def label(self):
        return f"ollama / {self.model}"

    def chat(self, messages, json_mode=False, max_tokens=700):
        try:
            r = requests.post(self.url + "/api/chat", timeout=settings.AI_TIMEOUT * 4,
                              json={"model": self.model, "messages": messages, "stream": False,
                                    "format": "json" if json_mode else None, "options": {"num_predict": max_tokens}})
        except requests.RequestException as e:
            raise LLMError(f"network: {e}")
        if not r.ok:
            raise LLMError(f"HTTP {r.status_code}")
        return r.json().get("message", {}).get("content", "")


def get_provider(org=None):
    """Return an LLMProvider or None (meaning: use the offline heuristic engine)."""
    kind = (org.ai_provider if org and org.ai_provider else settings.AI_PROVIDER) or "auto"
    if kind == "heuristic":
        return None
    if kind == "ollama":
        return Ollama((org.ai_base_url if org and org.ai_base_url else settings.OLLAMA_URL),
                      (org.ai_model if org and org.ai_model else settings.OLLAMA_MODEL))
    key = (decrypt(org.ai_key_enc) if org and org.ai_key_enc else "") or settings.AI_API_KEY
    if not key:
        return None
    return OpenAICompatible((org.ai_base_url if org and org.ai_base_url else settings.AI_BASE_URL), key,
                            (org.ai_model if org and org.ai_model else settings.AI_MODEL))


def extract_json(text):
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    s, e = text.find("{"), text.rfind("}")
    if s < 0 or e < 0:
        raise LLMError("no JSON in reply")
    return json.loads(text[s:e + 1])
