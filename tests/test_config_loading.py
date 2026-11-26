import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

import config
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph_app.agents.llm import build_llm

def test_config_gemini_model():
    assert hasattr(config, "GEMINI_MODEL")
    assert config.GEMINI_MODEL != ""

def test_build_llm_uses_gemini():
    llm = build_llm()
    assert isinstance(llm, ChatGoogleGenerativeAI)
    assert llm.model == config.GEMINI_MODEL

def test_config_frontend_origin():
    assert hasattr(config, "FRONTEND_ORIGIN")
    assert "localhost" in config.FRONTEND_ORIGIN

