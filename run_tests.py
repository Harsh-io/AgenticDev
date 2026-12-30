import sys
import pytest

if __name__ == "__main__":
    code = pytest.main(["-v", "tests/test_gemini_resilience.py", "tests/test_config_loading.py"])
    sys.exit(code)
