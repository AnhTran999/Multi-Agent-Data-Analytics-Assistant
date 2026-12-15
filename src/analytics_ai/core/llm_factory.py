"""Shared Gemini LLM factory for Multi-Agent Analytics & Onboarding Pipeline (LangChain + LangGraph compatible).

Reads configuration strictly from `.env`:
  - GEMINI_API_KEY
  - GEMINI_MODEL (default: gemini-3.5-flash-lite)
  - GEMINI_USE_VERTEXAI (default: false -> Google AI Studio)
  - GEMINI_TEMPERATURE (applied only to models that allow custom temperature)
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from dotenv import load_dotenv
from langchain_google_genai import ChatGoogleGenerativeAI

from analytics_ai.paths import REPO_ROOT

load_dotenv(REPO_ROOT / ".env")


def get_llm(
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    max_retries: int = 2,
) -> ChatGoogleGenerativeAI:
    """Return a configured ChatGoogleGenerativeAI instance compatible with LangGraph."""
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise ValueError(
            "Missing GEMINI_API_KEY in .env. Please set GEMINI_API_KEY before calling get_llm()."
        )

    model_name = model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    use_vertex = os.getenv("GEMINI_USE_VERTEXAI", "false").strip().lower() in (
        "true",
        "1",
        "yes",
    )

    kwargs: dict[str, Any] = {
        "model": model_name,
        "api_key": api_key,
        "max_retries": max_retries,
    }
    if use_vertex:
        kwargs["vertexai"] = True

    # gemini-3.5-* uses fixed sampling defaults and warns if temperature is passed
    if not model_name.startswith("gemini-3.5"):
        temp = (
            temperature
            if temperature is not None
            else float(os.getenv("GEMINI_TEMPERATURE", "0.0"))
        )
        kwargs["temperature"] = temp

    return ChatGoogleGenerativeAI(**kwargs)


def extract_text(message_or_content: Any) -> str:
    """Safely extract plain text from LangChain AIMessage or structured content blocks."""
    content = getattr(message_or_content, "content", message_or_content)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "".join(parts).strip()
    return str(content).strip()
