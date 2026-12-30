import asyncio
import os
import sys

sys.path.insert(0, "backend")
sys.path.insert(0, "tests")

print("1. Importing modules...", flush=True)
from unittest.mock import MagicMock, patch
from langchain_core.messages import AIMessage, HumanMessage
from langgraph_app.agents.llm import invoke_with_retry_and_fallback

print("2. Starting run...", flush=True)

async def run():
    print("3. Inside run...", flush=True)
    mock_success = AIMessage(content="Generated plan via active model")
    calls = []

    def mock_build(model=None, timeout=None, max_retries=1):
        print(f"--> mock_build called for model: {model}", flush=True)
        llm_instance = MagicMock()
        model_name = model or ""

        async def ainvoke(msgs):
            print(f"--> ainvoke called for model: {model_name}", flush=True)
            calls.append(model_name)
            if "discontinued" in model_name or "3.8" in model_name:
                raise Exception("404 NOT_FOUND: This model is no longer available to new users.")
            return mock_success

        llm_instance.ainvoke = ainvoke
        return llm_instance

    print("4. Entering patches...", flush=True)
    with patch("langgraph_app.agents.llm.get_model_fallback_chain", return_value=["discontinued-model", "gemini-3.5-flash-lite"]), \
         patch("langgraph_app.agents.llm.build_llm", side_effect=mock_build):
        print("5. Calling invoke_with_retry_and_fallback...", flush=True)
        response = await invoke_with_retry_and_fallback(
            [HumanMessage(content="Test prompt")],
            max_retries=2,
            timeout=5,
        )
        print("6. Response received:", response.content, flush=True)

asyncio.run(run())
print("7. Done!", flush=True)
