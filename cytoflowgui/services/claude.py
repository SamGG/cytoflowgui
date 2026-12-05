"""The Claude API. For now, only the check of a key: one request, made with the standard library. The
official `anthropic` SDK is worth its size only if the application itself comes to send prompts."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request

from .apikeys import mask

BASE_URL = "https://api.anthropic.com"
BASE_URL_ENV = "ANTHROPIC_BASE_URL"       # e.g. a gateway, as for the Anthropic tools
API_VERSION_HEADER = "2026-10-21"
TIMEOUT = 15.0       # seconds


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would send the headers, hence the key, to wherever it is redirected."""

    def redirect_request(self, *args, **kwargs):
        return None


def _open(request: urllib.request.Request):
    """Send the request (system proxy and certificates). Replaced by the tests."""
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT)


def _error_message(error: urllib.error.HTTPError) -> str:
    try:
        return str(json.loads(error.read(10_000))["error"]["message"])
    except Exception:  # noqa: BLE001 - not the JSON of the API: the status says enough
        return str(error.reason)


def check_key(key: str) -> tuple[bool, str]:
    """(accepted, message) for the user. Lists one model: no tokens are used. Blocking: not for the GUI
    thread."""
    key = key.strip()
    if not key:
        return False, "No key to test."
    base = (os.environ.get(BASE_URL_ENV, "").strip() or BASE_URL).rstrip("/")
    if not base.lower().startswith("https://"):
        return False, f"The key is not sent: {BASE_URL_ENV} must start with https://."
    try:
        request = urllib.request.Request(
            f"{base}/v1/models?limit=1",
            headers={"x-api-key": key, "anthropic-version": API_VERSION_HEADER, "User-Agent": "cytoflowgui"})
        with _open(request) as response:
            answer = json.loads(response.read(1_000_000))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            return False, "The key is refused (invalid or revoked)."
        if e.code == 403:
            return False, "The key is recognised but not allowed to do this."
        if 300 <= e.code < 400:
            return False, "The server redirects the request: the key is not sent further."
        return False, mask(f"The Claude API answered with an error ({e.code}): {_error_message(e)}", [key])
    except OSError:      # URLError, timeout, connection or certificate problem
        return False, "The Claude API cannot be reached: check the network or the proxy."
    except Exception as e:  # noqa: BLE001 - the text of the error may hold the key: only its type
        if isinstance(e, json.JSONDecodeError):
            return False, "The answer is not the one of the Claude API: check the network or the proxy."
        return False, f"The test failed ({type(e).__name__}): is the key complete, without odd characters?"
    if not isinstance(answer, dict) or "data" not in answer:
        return False, "The answer is not the one of the Claude API: check the network or the proxy."
    return True, "The key works."
