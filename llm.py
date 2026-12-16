"""
One tiny place that talks to the model for JSON answers.
Used by the action decider and the plan check (reasoning.py keeps its own call for now).
"""
import json
import os
import re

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
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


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


# Request parameters a provider may name when it refuses one (used to say WHICH, never to repeat the provider's text)
_PARAMETERS = ("reasoning_effort", "temperature", "max_tokens", "model")


def _provider_error(exc: Exception) -> dict:
    """Facts from a provider's error body, as our own fixed words: {"reason": one of bad_key / region / empty_message
    / "", "parameter": a name from _PARAMETERS or ""}. The body itself may echo the key or the prompt, so it is only
    searched, never returned. Gemini sends a LIST holding one {"error": {...}}; others send the object itself."""
    body = getattr(exc, "body", None)
    if isinstance(body, list):
        body = body[0] if body else None
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        body = body["error"]
    try:
        text = json.dumps(body, ensure_ascii=False, default=str).lower() if body else ""
    except (TypeError, ValueError):
        text = ""
    reason = ("bad_key" if "api_key_invalid" in text or "api key not valid" in text or "api key expired" in text else
              "region" if "location is not supported" in text else
              "empty_message" if "contents is not specified" in text or "contents are required" in text else "")
    message = str(body.get("message") or "").lower() if isinstance(body, dict) else ""
    named = str(body.get("param") or "").lower() if isinstance(body, dict) else ""
    parameter = next((p for p in _PARAMETERS if p == named or p in message), "")
    return {"reason": reason, "parameter": parameter}


def _as_llm_error(exc: Exception, base_url: str):
    """openai errors -> LLMError (None for anything else). Order matters: timeout is a kind of connection error."""
    import openai
    host = _host(base_url)
    status = getattr(exc, "status_code", None)
    if status == 400:
        why = _provider_error(exc)
        if why["reason"] == "bad_key":                       # Gemini answers a wrong key with 400, not 401
            return LLMError("auth", f"LLM: provider rejected the key (HTTP 400) at {host}: check NELLY_LLM_API_KEY "
                                    f"(no quotes or spaces around it)")
        detail = {"region": "the provider does not serve this location",
                  "empty_message": "a message in the request was empty"}.get(why["reason"]) or \
            (f"it did not accept the parameter '{why['parameter']}'" if why["parameter"]
             else "the provider did not say which part of the request is wrong")
        return LLMError("bad_request", f"LLM: provider refused the request (HTTP 400) at {host}: {detail}")
    if status == 404:
        return LLMError("not_found", f"LLM: model or address not found (HTTP 404) at {host}: check NELLY_LLM_MODEL, "
                                     f"NELLY_PLAN_MODEL and NELLY_LLM_BASE_URL")
    if isinstance(exc, openai.AuthenticationError):
        return LLMError("auth", f"LLM: provider rejected the key ({status or 401}) at {host}")
    if isinstance(exc, openai.RateLimitError):
        return LLMError("rate_limit", f"LLM: provider rate limit ({status or 429}) at {host}; try again later")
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

GEMINI_HOST = "generativelanguage.googleapis.com"
GEMINI_BASE_URL = f"https://{GEMINI_HOST}/v1beta/openai/"


def is_gemini(base_url: str) -> bool:
    return _host(base_url).split(":")[0].lower() == GEMINI_HOST


def _clean(value) -> str:
    """A setting without the quotes and spaces that a copy-paste or `$env:X = '"..."'` leaves around it."""
    return str(value or "").strip().strip("\"'").strip()


def _clean_base_url(url: str) -> str:
    """Gemini's OpenAI-compatible API lives under /openai/; its native address (…/v1beta) answers 404 to this client."""
    url = _clean(url)
    if is_gemini(url) and "/openai" not in url:
        return GEMINI_BASE_URL
    return url


def provider_settings() -> dict:
    """THE provider settings, for every model call (planner, decider, plan check, VLM verifier, understand).
    NELLY_LLM_* first. The legacy DASHSCOPE_* settings are used only when NO NELLY_LLM_* variable is set, so an old
    DashScope key is never sent to a new provider. `model` is None when no model is configured."""
    if any(os.getenv(k) for k in _NELLY_VARS):
        return {"key": _clean(os.getenv("NELLY_LLM_API_KEY")),
                "base_url": _clean_base_url(os.getenv("NELLY_LLM_BASE_URL")) or DEFAULT_BASE_URL,
                "model": _clean(os.getenv("NELLY_LLM_MODEL")) or None, "source": "NELLY_LLM_*"}
    return {"key": _clean(os.getenv("DASHSCOPE_API_KEY")),
            "base_url": _clean(os.getenv("DASHSCOPE_BASE_URL")) or DEFAULT_BASE_URL,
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
    if is_gemini(st["base_url"]) and "/openai" not in os.getenv("NELLY_LLM_BASE_URL", ""):
        lines.append(f"[startup] NOTE: NELLY_LLM_BASE_URL is Gemini's native address; using {GEMINI_BASE_URL}")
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


_refused = {}                # (host, model) -> optional parameters it refused: not sent again by this process


def _gemini_family(model: str):
    """(major, minor) of a Gemini model id; unversioned names ("gemini-flash-latest") count as the newest."""
    m = re.match(r"(?:models/)?gemini-(\d+)(?:\.(\d+))?(?![\d])", (model or "").lower())
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (99, 0)


def request_options(model: str, base_url: str, temperature, effort) -> dict:
    """The OPTIONAL parameters of one call, without those this provider and model are known to refuse.
    Gemini (ai.google.dev/gemini-api/docs/openai and /troubleshooting):
      * temperature: Gemini 3 and newer should run at their default, and the newest will refuse the parameter
      * reasoning_effort "minimal" is refused by the endpoint for some 3.x models, and "none" by 2.5 Pro and all 3.x;
        "low" is the nearest value they all take"""
    options = {"temperature": temperature}
    if effort:
        options["reasoning_effort"] = effort
    if is_gemini(base_url):
        family = _gemini_family(model)
        if family >= (3, 0):
            options.pop("temperature")
        can_switch_off = family < (3, 0) and "pro" not in model.lower()
        if effort == "minimal" or (effort == "none" and not can_switch_off):
            options["reasoning_effort"] = "low"
    if llm_max_tokens():
        options["max_tokens"] = llm_max_tokens()
    refused = _refused.get((_host(base_url), model), ())
    return {k: v for k, v in options.items() if k not in refused}


def create_chat(client, model: str, messages: list, base_url: str, temperature, effort):
    """One completion -> (response, options really used). On HTTP 400 an optional parameter is dropped and the call
    repeated: the one the provider names, otherwise reasoning_effort, then temperature. What turned out to be refused
    is remembered, so the next decision does not pay for the same refusal. A 400 about the key, the model or the
    messages is raised at once."""
    import openai
    options, dropped = request_options(model, base_url, temperature, effort), []
    while True:
        try:
            response = client.chat.completions.create(model=model, messages=messages, **options)
        except openai.BadRequestError as e:
            why = _provider_error(e)
            droppable = [p for p in ("reasoning_effort", "temperature") if p in options]
            if why["reason"] or not droppable or (why["parameter"] and why["parameter"] not in droppable):
                raise
            name = why["parameter"] or droppable[0]
            options.pop(name)
            dropped.append(name)
            continue
        if dropped:
            _refused.setdefault((_host(base_url), model), set()).update(dropped)
        return response, options


def answer_text(response) -> str:
    """The answer, "" when there is none (a blocked answer, or a token limit used up by thinking)."""
    choices = getattr(response, "choices", None) or []
    return (getattr(getattr(choices[0], "message", None), "content", None) or "").strip() if choices else ""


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
        # An empty answer is left out: Gemini refuses a request that holds an empty message.
        messages = messages + ([{"role": "assistant", "content": text[:2000]}] if text.strip() else []) + [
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
        if is_gemini(base_url) and selected_model == DEFAULT_MODEL:
            raise LLMError("config", "LLM: no Gemini model is set: set NELLY_LLM_MODEL (nothing was sent)")
        chosen_effort = reasoning_effort(effort)
        retried_403 = False
        while True:
            try:
                resp, used = create_chat(client, selected_model, messages, base_url, temperature, chosen_effort)
                chosen_effort = used.get("reasoning_effort")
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
        return answer_text(resp)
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
