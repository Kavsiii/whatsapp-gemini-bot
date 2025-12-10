import httpx

SYSTEM = "Reply briefly to the incoming sandbox WhatsApp text. Use plain text."


def clean_text(value, limit):
    return "".join(char for char in value if char.isprintable() or char in "\n\t").strip()[:limit]


class Gemini:
    def __init__(self, key, model):
        self.key = key
        self.model = model

    async def __call__(self, message, history):
        contents = []
        for user, assistant in history:
            contents.append({"role": "user", "parts": [{"text": user}]})
            contents.append({"role": "model", "parts": [{"text": assistant}]})
        contents.append({"role": "user", "parts": [{"text": message}]})
        try:
            async with httpx.AsyncClient(timeout=8) as client:
                response = await client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                    headers={"x-goog-api-key": self.key},
                    json={
                        "systemInstruction": {"parts": [{"text": SYSTEM}]},
                        "contents": contents,
                        "generationConfig": {"maxOutputTokens": 600},
                    },
                )
                response.raise_for_status()
            parts = response.json()["candidates"][0]["content"]["parts"]
            return "".join(part.get("text", "") for part in parts if not part.get("thought"))
        except httpx.HTTPStatusError as exc:
            raise RuntimeError(f"Gemini returned HTTP {exc.response.status_code}.") from exc
        except httpx.RequestError as exc:
            raise RuntimeError("Gemini was unavailable or timed out.") from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise RuntimeError("Gemini did not return a text reply.") from exc
