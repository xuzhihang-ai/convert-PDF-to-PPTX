"""Minimal OpenAI-compatible vision client.

Only depends on the standard library so the project keeps a small footprint.
Works with official OpenAI endpoints and with compatible gateways.
"""

import base64
import io
import json
import time
import urllib.error
import urllib.request

from PIL import Image

DEFAULT_BASE_URL = "https://www.cnxmai.com"
CHAT_PATH = "/v1/chat/completions"


class VisionError(RuntimeError):
    pass


def _chat_endpoint(base_url: str) -> str:
    """Accept either a host, a /v1 root, or a full chat-completions URL."""
    url = (base_url or DEFAULT_BASE_URL).strip().rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1"):
        return url + "/chat/completions"
    return url + CHAT_PATH


def encode_image(image_path: str, max_side: int = 1280, quality: int = 80) -> str:
    """Downscale and JPEG-encode a page image to keep token cost predictable."""
    img = Image.open(image_path).convert("RGB")
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


class VisionClient:
    """Chat-completions client used for page understanding."""

    def __init__(
        self,
        api_key: str,
        base_url: str = DEFAULT_BASE_URL,
        model: str = "gpt-6.2-sol",
        timeout: int = 180,
        retries: int = 2,
    ):
        if not api_key:
            raise VisionError(
                "Missing vision API key. Set VISION_API_KEY in the environment "
                "or in a local .env file."
            )
        self.api_key = api_key
        self.endpoint = _chat_endpoint(base_url)
        self.model = model
        self.timeout = timeout
        self.retries = retries

    def _post(self, payload: dict) -> dict:
        body = json.dumps(payload).encode("utf-8")
        last_error = ""
        for attempt in range(self.retries + 1):
            req = urllib.request.Request(
                self.endpoint,
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.api_key}",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "ignore")[:400]
                last_error = f"HTTP {exc.code}: {detail}"
                # 4xx other than rate limit will not fix themselves.
                if exc.code not in (408, 409, 429) and exc.code < 500:
                    raise VisionError(last_error) from exc
            except Exception as exc:  # network hiccup, timeout
                last_error = f"{type(exc).__name__}: {exc}"
            if attempt < self.retries:
                time.sleep(1.5 * (attempt + 1))
        raise VisionError(last_error or "vision request failed")

    def chat_json(
        self,
        prompt: str,
        image_path: str,
        system: str = "",
        max_tokens: int = 2000,
        temperature: float = 0.1,
    ) -> dict:
        """Send one image plus an instruction, and parse a JSON object back."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append(
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": "data:image/jpeg;base64,"
                            + encode_image(image_path)
                        },
                    },
                ],
            }
        )
        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        data = self._post(payload)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError) as exc:
            raise VisionError(f"unexpected response shape: {str(data)[:300]}") from exc

        if isinstance(content, list):  # some gateways return content parts
            content = "".join(
                part.get("text", "") for part in content if isinstance(part, dict)
            )
        return extract_json(content)


def extract_json(text: str) -> dict:
    """Pull the first JSON object out of a model reply."""
    if not text:
        raise VisionError("empty model reply")
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```")[1] if "```" in cleaned[1:] else cleaned
        cleaned = cleaned.lstrip("json").lstrip("JSON").strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise VisionError(f"no JSON object in reply: {text[:200]}")
    snippet = cleaned[start : end + 1]
    try:
        return json.loads(snippet)
    except json.JSONDecodeError:
        # Trailing commas are a common model slip.
        import re

        repaired = re.sub(r",\s*([}\]])", r"\1", snippet)
        try:
            return json.loads(repaired)
        except json.JSONDecodeError as exc:
            raise VisionError(f"invalid JSON: {exc}") from exc
