"""
Pluggable LLM client and shared response-parsing helpers.

Supports:
  - ollama (default, local at OLLAMA_HOST / http://localhost:11434)
  - openai / openai_compatible (OpenAI, Groq, OpenRouter, DeepSeek, Cerebras, MLX/vLLM)
  - gemini (Google Gemini REST API)
"""

import asyncio
import html
import os
import re
from typing import Optional

import httpx

try:
    import ollama
except ImportError:
    ollama = None


def clean_json(text: str) -> str:
    """Extract and sanitize a JSON object from raw LLM text."""
    text = html.unescape(text).strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1).strip()
    elif text.startswith("```"):
        text = re.sub(r"^```(?:json)?", "", text).rstrip("`").strip()
    obj_match = re.search(r"\{[\s\S]*\}", text)
    if obj_match:
        text = obj_match.group(0)
    text = re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", text)
    return text


def extract_code_block(text: str, language: Optional[str] = None) -> str:
    """Extract the first fenced code block from raw LLM output."""
    text = html.unescape(text)
    if language:
        m = re.search(rf"```(?:{re.escape(language)})?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
        if m:
            return m.group(1).strip()
    m = re.search(r"```[a-zA-Z0-9_+-]*\s*([\s\S]*?)```", text)
    return m.group(1).strip() if m else ""


class LLMClient:
    """Lightweight, env-configurable async LLM client with call/char telemetry."""

    def __init__(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
    ):
        self.provider = (provider or os.environ.get("LLM_PROVIDER", "ollama")).strip().lower()
        default_model = "mistral" if self.provider == "ollama" else (
            "gemini-2.5-flash" if self.provider == "gemini" else "gpt-4o-mini"
        )
        self.model = model or os.environ.get("LLM_MODEL") or default_model
        self.base_url = (
            base_url
            or os.environ.get("LLM_BASE_URL")
            or os.environ.get("OLLAMA_HOST")
            or ("http://localhost:11434" if self.provider == "ollama" else "https://api.openai.com/v1")
        ).rstrip("/")
        self.api_key = api_key or os.environ.get("LLM_API_KEY", "")
        self.calls = 0
        self.prompt_chars = 0
        self.response_chars = 0

        self._ollama_client = None
        if self.provider == "ollama" and ollama is not None:
            self._ollama_client = ollama.Client(host=self.base_url)

    async def generate(
        self,
        prompt: str,
        system: str = "",
        max_tokens: int = 1200,
        temperature: float = 0.1,
    ) -> str:
        """Generate a text completion from the configured provider."""
        self.calls += 1
        self.prompt_chars += len(system) + len(prompt)

        if self.provider == "ollama":
            text = await self._generate_ollama(prompt, system, max_tokens, temperature)
        elif self.provider == "gemini":
            text = await self._generate_gemini(prompt, system, max_tokens, temperature)
        elif self.provider in ("openai", "openai_compatible", "groq", "openrouter", "deepseek"):
            text = await self._generate_openai(prompt, system, max_tokens, temperature)
        else:
            raise ValueError(f"Unsupported LLM_PROVIDER: {self.provider}")

        self.response_chars += len(text)
        return text

    async def _generate_ollama(
        self, prompt: str, system: str, max_tokens: int, temperature: float
    ) -> str:
        full_prompt = f"{system}\n\n{prompt}" if system else prompt
        if self._ollama_client is not None:
            loop = asyncio.get_running_loop()
            resp = await loop.run_in_executor(
                None,
                lambda: self._ollama_client.generate(
                    model=self.model,
                    prompt=full_prompt,
                    stream=False,
                    options={"num_predict": max_tokens, "temperature": temperature},
                ),
            )
            return resp.get("response", "")

        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{self.base_url}/api/generate",
                json={
                    "model": self.model,
                    "prompt": full_prompt,
                    "stream": False,
                    "options": {"num_predict": max_tokens, "temperature": temperature},
                },
            )
            resp.raise_for_status()
            return resp.json().get("response", "")

    async def _generate_openai(
        self, prompt: str, system: str, max_tokens: int, temperature: float
    ) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json={
                    "model": self.model,
                    "messages": messages,
                    "max_tokens": max_tokens,
                    "temperature": temperature,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return data["choices"][0]["message"]["content"]

    async def _generate_gemini(
        self, prompt: str, system: str, max_tokens: int, temperature: float
    ) -> str:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent?key={self.api_key}"
        )
        payload: dict = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "maxOutputTokens": max_tokens,
                "temperature": temperature,
            },
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}

        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
