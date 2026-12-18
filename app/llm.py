"""The only place that talks to an LLM. Switch providers in .env, not in the UI."""
import time
from datetime import date
import threading

from pydantic import BaseModel

from .config import GEMINI_FALLBACK_MODEL, GEMINI_MODEL, LLM_PROVIDER, api_key

# Free tiers allow only a few requests per minute: keep a gap between calls
MIN_INTERVAL_SECONDS = 4.5
_lock = threading.Lock()
_last_call = 0.0


class LLMError(Exception):
    pass


def _throttle():
    global _last_call
    with _lock:
        wait = MIN_INTERVAL_SECONDS - (time.monotonic() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.monotonic()


_exhausted: dict[str, date] = {}     # model -> the day its daily quota ran out


def current_model() -> str:
    """The main model, or the fallback while the main model's daily quota is used up."""
    return GEMINI_FALLBACK_MODEL if _exhausted.get(GEMINI_MODEL) == date.today() and GEMINI_FALLBACK_MODEL else GEMINI_MODEL


def generate(prompt: str, schema: type[BaseModel], system: str = "") -> BaseModel:
    """Ask the model for JSON matching `schema` and return it parsed."""
    if LLM_PROVIDER != "gemini":
        raise LLMError(f"LLM_PROVIDER={LLM_PROVIDER} is not supported yet")
    if not api_key():
        raise LLMError("No Gemini API key yet: add one in the app")

    from google import genai
    from google.genai import errors, types

    client = genai.Client(api_key=api_key(), http_options=types.HttpOptions(timeout=120_000))
    config = types.GenerateContentConfig(
        system_instruction=system or None,
        response_mime_type="application/json",
        response_schema=schema,
        temperature=0.2,
    )
    busy_fallback = False      # the main model stayed overloaded: use the lighter one for this request
    for attempt in range(4):
        _throttle()
        model = GEMINI_FALLBACK_MODEL if busy_fallback else current_model()
        try:
            resp = client.models.generate_content(model=model, contents=prompt, config=config)
        except errors.APIError as e:
            # 429 = rate limit, 5xx = busy: wait and try again
            daily_quota_gone = "PerDay" in str(e) or "per day" in str(e).lower()
            if daily_quota_gone and model != GEMINI_FALLBACK_MODEL and GEMINI_FALLBACK_MODEL:
                # The main model's free daily quota is small: carry on with the lighter model until tomorrow
                _exhausted[model] = date.today()
                continue
            if getattr(e, "code", None) in (500, 503, 504) and attempt >= 1 and GEMINI_FALLBACK_MODEL and model != GEMINI_FALLBACK_MODEL:
                busy_fallback = True       # overloaded twice in a row: the lighter model is usually free
                continue
            if getattr(e, "code", None) in (429, 500, 503, 504) and attempt < 3 and not daily_quota_gone:
                time.sleep(15 * (attempt + 1))
                continue
            raise LLMError(f"Gemini error: {e}") from e
        if resp.parsed is not None:
            return resp.parsed
        try:
            return schema.model_validate_json(resp.text or "")
        except Exception as e:
            if attempt < 3:
                continue
            raise LLMError(f"Gemini returned unreadable JSON: {(resp.text or '')[:200]}") from e
    raise LLMError("Gemini did not answer after 4 tries")


def check_key(key: str) -> str | None:
    """None if the key works, else a short reason. Looks the model up, which costs no generation quota."""
    from google import genai
    from google.genai import errors, types
    try:
        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=20_000))   # keep a reference: it closes when collected
        client.models.get(model=GEMINI_MODEL)
        return None
    except errors.APIError as e:
        if getattr(e, "code", None) in (400, 401, 403):
            return "Google didn't accept this key. Copy it again from AI Studio, the whole line."
        return None          # Gemini busy or similar: the key itself may be fine
    except Exception as e:
        return f"Couldn't reach Google to check the key: {type(e).__name__}"
