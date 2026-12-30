
from google import genai
from config import GEMINI_API_KEY

client = genai.Client(api_key=GEMINI_API_KEY)

models = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

for model in models:
    try:
        print(f"\nTesting {model}...")

        response = client.models.generate_content(
            model=model,
            contents="Reply with: Model working!"
        )

        print("SUCCESS:", response.text)

    except Exception as e:
        print(f"FAILED: {type(e).__name__}: {e}")
