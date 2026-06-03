"""
Pluggable LLM backends. All free options. Pick one in config.yaml.

  gemini  -> Google Gemini free tier   (recommended: generous, fast)
  groq    -> Groq free tier             (very fast, generous)
  hf      -> Hugging Face inference     (free tier is TINY, ~handful/day)
  ollama  -> local model, $0 forever    (needs a decent machine, no GPU ok but slow)

Each backend exposes one function: complete(prompt, system) -> str
Only the standard library + the one SDK you actually use is needed.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

# Some providers (e.g. Groq) sit behind Cloudflare, which blocks the default
# "Python-urllib/x.y" User-Agent with a 403 (Cloudflare error 1010). Send a plain
# one so requests aren't rejected before they ever reach the API.
_USER_AGENT = "resume-engine/1.0"


def _http_json(url, payload, headers, timeout=120, retries=4):
    """POST JSON and return the parsed response.

    Retries on HTTP 429 (rate limit) with backoff — the free tiers (Groq's 12k
    tokens/min especially) hit this routinely when tailoring several jobs in a row.
    Honors the provider's suggested wait ("try again in Xs") when present.
    """
    data = json.dumps(payload).encode("utf-8")
    headers = {"User-Agent": _USER_AGENT, **headers}
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")
            if e.code == 429 and attempt < retries:
                # Use the API's suggested delay if given, else exponential backoff.
                m = re.search(r"try again in ([\d.]+)\s*s", body)
                wait = float(m.group(1)) + 0.5 if m else 2 ** attempt
                time.sleep(min(wait, 30))
                continue
            # Surface the response body — it carries the real reason (bad key, bad
            # model, rate limit), which the bare HTTPError otherwise hides.
            raise RuntimeError(f"HTTP {e.code} from {url}\n{body[:600]}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            # Transient network blips (connection reset, timeout) — retry, then give up.
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"Network error talking to {url}: {e}") from None


class Backend:
    def complete(self, prompt: str, system: str = "") -> str:
        raise NotImplementedError


class GeminiBackend(Backend):
    """Google Gemini free tier. Get a key at https://aistudio.google.com/apikey"""
    def __init__(self, api_key=None, model="gemini-2.0-flash"):
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY")
        self.model = model
        if not self.api_key:
            raise RuntimeError("Set GEMINI_API_KEY (env var or config).")

    def complete(self, prompt, system=""):
        url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
               f"{self.model}:generateContent?key={self.api_key}")
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.4, "maxOutputTokens": 2048},
        }
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        out = _http_json(url, payload, {"Content-Type": "application/json"})
        return out["candidates"][0]["content"]["parts"][0]["text"]


class GroqBackend(Backend):
    """Groq free tier (OpenAI-compatible). Key at https://console.groq.com/keys"""
    def __init__(self, api_key=None, model="llama-3.3-70b-versatile"):
        self.api_key = api_key or os.environ.get("GROQ_API_KEY")
        self.model = model
        if not self.api_key:
            raise RuntimeError("Set GROQ_API_KEY (env var or config).")

    def complete(self, prompt, system=""):
        url = "https://api.groq.com/openai/v1/chat/completions"
        msgs = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": "user", "content": prompt}]
        payload = {"model": self.model, "messages": msgs, "temperature": 0.4}
        headers = {"Content-Type": "application/json",
                   "Authorization": f"Bearer {self.api_key}"}
        out = _http_json(url, payload, headers)
        return out["choices"][0]["message"]["content"]


class HFBackend(Backend):
    """Hugging Face serverless inference. Free tier is very small; use for testing."""
    def __init__(self, api_key=None, model="meta-llama/Llama-3.1-8B-Instruct"):
        self.api_key = api_key or os.environ.get("HF_TOKEN")
        self.model = model
        if not self.api_key:
            raise RuntimeError("Set HF_TOKEN (env var or config).")

    def complete(self, prompt, system=""):
        url = "https://router.huggingface.co/v1/chat/completions"
        msgs = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": "user", "content": prompt}]
        payload = {"model": self.model, "messages": msgs, "temperature": 0.4}
        headers = {"Content-Type": "application/json",
                   "Authorization": f"Bearer {self.api_key}"}
        out = _http_json(url, payload, headers)
        return out["choices"][0]["message"]["content"]


class OllamaBackend(Backend):
    """Local model. $0 forever. Install ollama, run `ollama pull llama3.1:8b`."""
    def __init__(self, model="llama3.1:8b", host="http://localhost:11434"):
        self.model = model
        self.host = host

    def complete(self, prompt, system=""):
        url = f"{self.host}/api/chat"
        msgs = ([{"role": "system", "content": system}] if system else []) + \
               [{"role": "user", "content": prompt}]
        payload = {"model": self.model, "messages": msgs, "stream": False,
                   "options": {"temperature": 0.4}}
        out = _http_json(url, payload, {"Content-Type": "application/json"})
        return out["message"]["content"]


def get_backend(cfg: dict) -> Backend:
    name = cfg.get("provider", "gemini").lower()
    key = cfg.get("api_key")  # optional; env var also works
    model = cfg.get("model")
    if name == "gemini":
        return GeminiBackend(key, model or "gemini-2.0-flash")
    if name == "groq":
        return GroqBackend(key, model or "llama-3.3-70b-versatile")
    if name == "hf":
        return HFBackend(key, model or "meta-llama/Llama-3.1-8B-Instruct")
    if name == "ollama":
        return OllamaBackend(model or "llama3.1:8b",
                             cfg.get("host", "http://localhost:11434"))
    raise ValueError(f"Unknown provider: {name}")
