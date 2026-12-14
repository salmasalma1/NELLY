"""
One tiny place that talks to the model for JSON answers.
Used by the action decider and the plan check (reasoning.py keeps its own call for now).
"""
import json
import os
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass


class LLMUnavailable(RuntimeError):
    """No key / no client: the caller decides what an honest fallback is."""


class LLMError(RuntimeError):
    """The provider answered with an error or could not be reached. The message names the kind and the provider host;
    it never contains the key (the provider's own text, which may echo it, is not used)."""
    def __init__(self, kind: str, message: str | None = None, *, status_code=None, retry_after_seconds=None):
        if message is None:  # retain the original one-argument RuntimeError constructor for callers/tests
            message, kind = kind, "status"
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code
        self.retry_after_seconds = retry_after_seconds


def _retry_after(exc):
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", {}) or {}
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if not raw:
        return None
    try:
        return max(0, min(86400, int(float(raw))))
    except (TypeError, ValueError):
        try:
            when = parsedate_to_datetime(str(raw))
            if when.tzinfo is None:
                when = when.replace(tzinfo=timezone.utc)
            return max(0, min(86400, int((when - datetime.now(timezone.utc)).total_seconds())))
        except (TypeError, ValueError, OverflowError):
            return None


DEFAULT_TIMEOUT_S = 60.0


def llm_timeout() -> float:
    """NELLY_LLM_TIMEOUT: seconds the client waits for the provider (default 60)."""
    try:
        v = float(os.getenv("NELLY_LLM_TIMEOUT", DEFAULT_TIMEOUT_S))
        return v if v > 0 else DEFAULT_TIMEOUT_S
    except ValueError:
        return DEFAULT_TIMEOUT_S


DEFAULT_RETRIES = 2


def llm_retries() -> int:
    """NELLY_LLM_RETRIES: how many times the client retries a failed call (503, timeout, connection). Default 2, max 8."""
    try:
        v = int(os.getenv("NELLY_LLM_RETRIES", DEFAULT_RETRIES))
        return min(max(v, 0), 8)
    except ValueError:
        return DEFAULT_RETRIES


def _host(url: str) -> str:
    from urllib.parse import urlparse
    return urlparse(url or "").netloc or "unknown host"


def _as_llm_error(exc: Exception, base_url: str):
    """openai errors -> LLMError (None for anything else). Order matters: timeout is a kind of connection error."""
    import openai
    host = _host(base_url)
    status = getattr(exc, "status_code", None)
    if isinstance(exc, openai.AuthenticationError):
        return LLMError("auth", f"LLM: provider rejected the key ({status or 401}) at {host}", status_code=status or 401)
    if isinstance(exc, openai.RateLimitError):
        return LLMError("rate_limit", f"LLM: provider rate limit ({status or 429}) at {host}; try again later",
                         status_code=status or 429, retry_after_seconds=_retry_after(exc))
    if isinstance(exc, openai.APITimeoutError):
        return LLMError("timeout", f"LLM: {host} did not answer within {llm_timeout():.0f} s (NELLY_LLM_TIMEOUT)")
    if isinstance(exc, openai.APIConnectionError):
        return LLMError("connection", f"LLM: cannot reach the provider {host} (connection error)")
    if isinstance(exc, openai.APIStatusError):
        if status == 403:
            return LLMError("status", f"LLM: provider refused the request (HTTP 403) at {host}: key rejected, "
                                      f"quota, or the gateway blocked it (check NELLY_LLM_API_KEY)")
        return LLMError("status", f"LLM: provider error (HTTP {status}) at {host}")
    return None


DEFAULT_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"
DEFAULT_MODEL = "qwen3-vl-plus"
_NELLY_VARS = ("NELLY_LLM_API_KEY", "NELLY_LLM_BASE_URL", "NELLY_LLM_MODEL")


def provider_settings() -> dict:
    """THE provider settings, for every model call (planner, decider, plan check, VLM verifier, understand).
    NELLY_LLM_* first. The legacy DASHSCOPE_* settings are used only when NO NELLY_LLM_* variable is set, so an old
    DashScope key is never sent to a new provider. `model` is None when no model is configured."""
    if any(os.getenv(k) for k in _NELLY_VARS):
        return {"key": os.getenv("NELLY_LLM_API_KEY", ""),
                "base_url": os.getenv("NELLY_LLM_BASE_URL") or DEFAULT_BASE_URL,
                "model": os.getenv("NELLY_LLM_MODEL") or None, "source": "NELLY_LLM_*"}
    return {"key": os.getenv("DASHSCOPE_API_KEY", ""),
            "base_url": os.getenv("DASHSCOPE_BASE_URL") or DEFAULT_BASE_URL,
            "model": None, "source": "DASHSCOPE_* (legacy)"}


def _key() -> str:
    return provider_settings()["key"]


def _base_url() -> str:
    return provider_settings()["base_url"]


def startup_lines() -> list:
    """What run.py prints at start: provider host and model (never the key), and a warning when a base URL is set
    without a model (the built-in default model would be sent to that provider)."""
    st = provider_settings()
    model = st["model"] or f"{DEFAULT_MODEL} (built-in default)"
    lines = [f"[startup] LLM: provider host {_host(st['base_url'])}, model {model}, settings from {st['source']}"
             + ("" if available() else "; NO KEY (planning needs one)")]
    if os.getenv("NELLY_LLM_BASE_URL") and not os.getenv("NELLY_LLM_MODEL"):
        lines.append(f"[startup] WARNING: NELLY_LLM_BASE_URL is set but NELLY_LLM_MODEL is not: the built-in "
                     f"default model {DEFAULT_MODEL!r} would be sent to {_host(st['base_url'])}. Set NELLY_LLM_MODEL.")
    return lines


def available() -> bool:
    key = _key()
    return bool(key) and "PUT_YOUR_KEY" not in key


_KEEP_ESCAPE = re.compile(r'(\\\\|\\"|\\/|\\u[0-9a-fA-F]{4})|\\')


def loads_lenient(text: str):
    """json.loads, and if that fails ONE repair: every backslash that is not a complete JSON escape
    (a pair, \\", \\/ or \\uXXXX) is a literal backslash. Models often write a Windows path such as
    D:\\11.22.63 with single backslashes; `\\1` is not a JSON escape, so the whole answer was refused.
    Strict parsing is always tried first and a clean answer is never touched. Raises ValueError as before."""
    try:
        return json.loads(text)
    except ValueError:
        pass
    fixed = _KEEP_ESCAPE.sub(lambda m: m.group(1) or "\\\\", text)
    for candidate in (text, fixed):
        # strict=False: a raw tab / line break inside a string (models put them in long texts) is accepted
        try:
            return json.loads(candidate, strict=False)
        except ValueError:
            pass
        # one complete JSON value followed by extra words ("[...] Hope this helps") -> the value
        try:
            value, _end = json.JSONDecoder(strict=False).raw_decode(candidate.lstrip())
            return value
        except ValueError:
            pass
    return json.loads(fixed)                                 # raises ValueError as before


def _json_span(text: str) -> str:
    """The outermost {...} or [...] of an answer, starting at whichever opens FIRST. A cut-off object must not be
    mistaken for the array inside it (["alt","d"]); an unclosed object is returned whole so it fails and is re-asked."""
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        return text
    i = min(starts)
    close = "}" if text[i] == "{" else "]"
    j = text.rfind(close)
    return text[i:j + 1] if j > i else text[i:]


def parse_json(text: str):
    """Parse a model answer into JSON the same way everywhere (first opener, lenient Windows paths). Raises ValueError."""
    return loads_lenient(_json_span(text))


def llm_max_tokens():
    """Optional NELLY_LLM_MAX_TOKENS: an upper bound for one answer. Unset = the provider's own default."""
    try:
        n = int(os.getenv("NELLY_LLM_MAX_TOKENS", "") or 0)
    except ValueError:
        n = 0
    return n if n > 0 else None


REASONING_EFFORTS = ("none", "minimal", "low", "medium", "high")


def reasoning_effort(value=None):
    """The reasoning effort to send, or None for the provider's default. `value` None -> NELLY_LLM_REASONING_EFFORT
    (the per-action decider); "" -> provider default. Reasoning models are much faster with "minimal" / "low"."""
    raw = os.getenv("NELLY_LLM_REASONING_EFFORT", "") if value is None else value
    raw = str(raw or "").strip().lower()
    return raw if raw in REASONING_EFFORTS else None


def chat_json(system: str, user: str, model: str = "qwen3-vl-plus", temperature: float = 0.0, **kw):
    """Returns the parsed JSON object/array. Raises LLMUnavailable, LLMError or ValueError(raw text)."""
    if not available():
        raise LLMUnavailable("no API key: set DASHSCOPE_API_KEY (or NELLY_LLM_API_KEY)")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    text = chat_text(messages, model=model, temperature=temperature, **kw)
    for attempt in (1, 2):
        try:
            return loads_lenient(_json_span(text))
        except Exception as e:                               # noqa: BLE001
            if attempt == 2:
                raise ValueError(f"unparseable model answer (after one re-ask; {type(e).__name__}: "
                                 f"{str(e)[:120]}): {text[:400]!r}") from e
        # ONE re-ask: a cut or badly quoted answer is usually fixed by asking again for plain JSON.
        messages = messages + [
            {"role": "assistant", "content": text[:2000]},
            {"role": "user", "content": "That was not valid JSON (it may have been cut off or had quotes inside a "
                                        "string). Answer again with ONLY one complete JSON value (the object or array "
                                        "that was asked for), a very short "
                                        "\"why\" with no double quotes inside it, and Windows paths with doubled "
                                        "backslashes."}]
        text = chat_text(messages, model=model, temperature=temperature, **kw)


def chat_text(messages: list, model: str = "qwen3-vl-plus", temperature: float = 0.0, force_model: bool = False,
              effort=None) -> str:
    """One chat call -> answer text; records duration without retaining prompts or responses."""
    if not available():
        raise LLMUnavailable("no API key: set NELLY_LLM_API_KEY (or the legacy DASHSCOPE_API_KEY)")

    from time import perf_counter, sleep
    from gateway.performance import record_duration

    started = perf_counter()
    outcome = "ok"
    error_type = None
    base_url = _base_url()
    selected_model = model
    try:
        import openai
        client = openai.OpenAI(api_key=_key(), base_url=base_url, timeout=llm_timeout(), max_retries=llm_retries())
        if not force_model:                                  # force_model: the caller named this model on purpose
            selected_model = provider_settings()["model"] or model
        extra = {"max_tokens": llm_max_tokens()} if llm_max_tokens() else {}
        chosen_effort = reasoning_effort(effort)
        retried_403 = False
        while True:
            try:
                try:
                    resp = client.chat.completions.create(
                        model=selected_model, temperature=temperature, messages=messages,
                        **extra, **({"reasoning_effort": chosen_effort} if chosen_effort else {}))
                except openai.BadRequestError:
                    if not chosen_effort:
                        raise
                    chosen_effort = None                     # this model/provider refuses the setting: ask without it
                    resp = client.chat.completions.create(model=selected_model, temperature=temperature,
                                                          messages=messages, **extra)
            except Exception as e:                           # noqa: BLE001
                err = _as_llm_error(e, base_url)
                if err is None:
                    raise
                # Some OpenAI-compatible gateways answer 403 for a moment (routing / quota blip) while the
                # key itself is fine: one short retry, then report honestly. The SDK never retries a 403,
                # and one transient 403 must not kill the whole task.
                if getattr(e, "status_code", None) == 403 and not retried_403:
                    retried_403 = True
                    sleep(2.0)
                    continue
                raise err from None                          # provider text may echo a secret
            break
        return (resp.choices[0].message.content or "").strip()
    except Exception as exc:
        outcome = "error"
        error_type = type(exc).__name__
        raise
    finally:
        metadata = {"model": selected_model, "provider_host": _host(base_url),
                    "sdk_retries": llm_retries(), "timeout_s": llm_timeout(),
                    "reasoning_effort": locals().get("chosen_effort")}
        if error_type:
            metadata["error_type"] = error_type
        record_duration("llm.request", (perf_counter() - started) * 1000, outcome, metadata)
