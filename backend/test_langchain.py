"""
backend/test_langchain.py

Integration check for LangChain's ChatGoogleGenerativeAI using the exact
configuration and Python environment used by FastAPI.
"""

from __future__ import annotations

import os
import sys

# Ensure backend directory is in sys.path regardless of working directory
_BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from config import (
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODEL,
    GEMINI_MODEL,
    GEMINI_TIMEOUT_SECONDS,
)
from langchain_core.messages import HumanMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph_app.agents.llm import _redact_secrets, extract_text_from_content


def run_model_check(model_name: str) -> bool:
    print(f"\nTesting LangChain ChatGoogleGenerativeAI with '{model_name}'...")
    try:
        llm = ChatGoogleGenerativeAI(
            model=model_name,
            api_key=GEMINI_API_KEY,
            timeout=GEMINI_TIMEOUT_SECONDS,
            max_retries=1,
        )
        response = llm.invoke([HumanMessage(content="Reply with: Model working!")])
        text = extract_text_from_content(response.content)
        print("SUCCESS:", text)
        return True
    except Exception as exc:
        print(f"FAILED: {type(exc).__name__}: {_redact_secrets(repr(exc))}")
        return False


def main() -> int:
    models = list(dict.fromkeys([GEMINI_MODEL, GEMINI_FALLBACK_MODEL]))
    print(f"Python executable: {sys.executable}")
    print(f"Configured models: {models}")
    print(f"GEMINI_API_KEY configured: {bool(GEMINI_API_KEY)}")

    results = [run_model_check(model) for model in models]
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
