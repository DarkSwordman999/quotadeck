"""Bounded GET-only JSON client. Tight endpoints and no credential redirects."""

import json
import urllib.request
import urllib.error
from urllib.parse import urlparse


class ProviderError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderError("redirect refused")


def get_json(url, headers=None, timeout=8):
    parsed = urlparse(url)
    local = parsed.scheme == "http" and parsed.hostname == "127.0.0.1"
    if not local and (
        parsed.scheme != "https"
        or parsed.hostname not in {"api.anthropic.com", "openrouter.ai"}
    ):
        raise ProviderError("unapproved endpoint")
    # Local calls never leave the device by way of an environment proxy.
    handlers = [NoRedirect()]
    if local:
        handlers.append(urllib.request.ProxyHandler({}))
    client = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Accept": "application/json",
            "User-Agent": "QuotaDeck/0.1",
            **(headers or {}),
        },
    )
    try:
        with client.open(req, timeout=timeout) as response:
            payload = response.read(4_000_001)
            if len(payload) > 4_000_000:
                raise ProviderError("response too large")
            data = json.loads(payload)
            if not isinstance(data, dict):
                raise ProviderError("invalid response")
            return data
    except urllib.error.HTTPError as error:
        # Never log response bodies or headers; error texts can contain secrets.
        raise ProviderError(f"HTTP {error.code}") from None
    except (OSError, ValueError, urllib.error.URLError):
        raise ProviderError("connection or response unavailable") from None
