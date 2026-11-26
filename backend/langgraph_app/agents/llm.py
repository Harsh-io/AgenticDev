"""
langgraph_app/agents/llm.py

Builds the shared LLM using Gemini as the sole inference provider.
"""

from __future__ import annotations

import logging

from langchain_google_genai import ChatGoogleGenerativeAI

from config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
)


logger = logging.getLogger("agenticdev.llm")


def build_llm(temperature: float = 0.3) -> ChatGoogleGenerativeAI:
    """
    Returns a Gemini chat model instance for agent inference.
    """
    logger.info(
        "LLM configured: provider=gemini, model=%s, temperature=%.2f",
        GEMINI_MODEL,
        temperature,
    )

    return ChatGoogleGenerativeAI(
        model=GEMINI_MODEL,
        api_key=GEMINI_API_KEY,
        temperature=temperature,
        timeout=120,
    )
