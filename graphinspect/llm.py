"""Client for an explicitly configured chat-completions endpoint."""

import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


class ChatModel:
    def __init__(self):
        self.endpoint = os.environ.get("GRAPHINSPECT_LLM_URL", "")
        self.model = os.environ.get("GRAPHINSPECT_LLM_MODEL", "")
        self.key = os.environ.get("GRAPHINSPECT_LLM_KEY")
        parsed = urlparse(self.endpoint)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or not self.model
        ):
            raise ValueError(
                "Set GRAPHINSPECT_LLM_URL (full chat-completions URL) and GRAPHINSPECT_LLM_MODEL"
            )
        if parsed.scheme == "http" and parsed.hostname not in {
            "localhost",
            "127.0.0.1",
            "::1",
        }:
            raise ValueError("Use HTTPS for a non-local LLM endpoint")

    def complete(self, instruction: str, payload: dict) -> dict:
        body = {
            "model": self.model,
            "temperature": 0,
            "max_tokens": 1024,
            "messages": [
                {
                    "role": "system",
                    "content": instruction + " Respond with a JSON object only.",
                },
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        request = Request(
            self.endpoint, json.dumps(body).encode(), headers, method="POST"
        )
        try:
            with urlopen(request, timeout=60) as response:
                data = json.loads(response.read())
        except HTTPError as error:
            raise ValueError(f"LLM endpoint returned HTTP {error.code}") from error
        except URLError as error:
            raise ValueError(f"LLM endpoint unavailable: {error.reason}") from error
        except TimeoutError as error:
            raise ValueError("LLM endpoint timed out") from error
        try:
            content = data["choices"][0]["message"]["content"].strip()
            if content.startswith("```") and content.endswith("```"):
                content = content.split("\n", 1)[1][:-3].strip()
            parsed = json.loads(content)
        except (AttributeError, IndexError, KeyError, TypeError, ValueError) as error:
            raise ValueError("LLM returned an invalid JSON completion") from error
        if not isinstance(parsed, dict):
            raise ValueError("LLM completion must be a JSON object")
        return parsed
