"""Plivo telephony: REST call creation, webhook signatures (V3) and audio-stream XML.

Based on Plivo's documentation (read 2026-12-22): Create a Call, the <Stream> XML element, the audio-streaming
WebSocket protocol and V3 signature validation. Every live call still passes `assert_call_allowed` first.
"""

import base64
import hashlib
import hmac
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlsplit, urlunsplit
from xml.sax.saxutils import escape

import httpx

API_BASE = "https://api.plivo.com"


class PlivoError(RuntimeError):
    pass


class PlivoClient:
    def __init__(
        self,
        auth_id: str,
        auth_token: str,
        *,
        base_url: str = API_BASE,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        self.auth_id, self._token = auth_id, auth_token
        self.base_url, self._transport, self._timeout = base_url.rstrip("/"), transport, timeout

    async def create_call(
        self,
        *,
        from_: str,
        to: str,
        answer_url: str,
        hangup_url: str,
        ring_url: str | None = None,
        ring_timeout: int = 30,
        time_limit: int = 300,
    ) -> str:
        """Start an outbound call. Returns Plivo's request_uuid (the CallUUID arrives in the callbacks)."""
        body: dict[str, Any] = {
            "from": from_.lstrip("+"),
            "to": to.lstrip("+"),
            "answer_url": answer_url,
            "answer_method": "POST",
            "hangup_url": hangup_url,
            "hangup_method": "POST",
            "ring_timeout": ring_timeout,
            "time_limit": time_limit,
        }
        if ring_url:
            body.update(ring_url=ring_url, ring_method="POST")
        url = f"{self.base_url}/v1/Account/{self.auth_id}/Call/"
        async with httpx.AsyncClient(transport=self._transport, timeout=self._timeout) as c:
            r = await c.post(url, json=body, auth=(self.auth_id, self._token))
        if r.status_code >= 400:
            raise PlivoError(f"Plivo refused the call: HTTP {r.status_code}: {r.text[:200]}")
        data = r.json()
        rid = data.get("request_uuid")
        if not rid:
            raise PlivoError(f"Unexpected Plivo response: {str(data)[:200]}")
        return str(rid[0] if isinstance(rid, list) else rid)


# ---------------------------------------------------------------- signatures (V3)
def _sign(base: str, token: str) -> str:
    return base64.b64encode(hmac.new(token.encode(), base.encode(), hashlib.sha256).digest()).decode()


def signature_base(method: str, url: str, nonce: str, params: dict[str, str] | None = None) -> str:
    """POST: full URL + each parameter name and value (sorted by name, no separators) + "." + nonce.
    GET: the full URL as received (parameters are in the query) + "." + nonce."""
    base = url
    if method.upper() == "POST" and params:
        base += "".join(f"{k}{params[k]}" for k in sorted(params))
    return f"{base}.{nonce}"


def stream_signature_base(stream_url: str, nonce: str) -> str:
    """Audio streams sign the configured stream URL: path URL-decoded, query decoded and sorted, then "." + nonce."""
    parts = urlsplit(stream_url)
    query = "&".join(f"{k}={v}" for k, v in sorted(parse_qsl(parts.query, keep_blank_values=True)))
    canonical = urlunsplit((parts.scheme, parts.netloc, unquote(parts.path), query, ""))
    return f"{canonical}.{nonce}"


def valid_signature(header: str | None, base: str, token: str) -> bool:
    """The header may carry several comma-separated signatures (token rotation): any match is accepted."""
    if not header:
        return False
    expected = _sign(base, token)
    return any(hmac.compare_digest(expected, s.strip()) for s in header.split(","))


# ---------------------------------------------------------------- XML
def stream_xml(ws_url: str, *, status_callback_url: str | None = None) -> str:
    """Two-way 8 kHz μ-law stream that keeps the call alive until our WebSocket closes."""
    attrs = 'bidirectional="true" keepCallAlive="true" contentType="audio/x-mulaw;rate=8000" streamTimeout="900"'
    if status_callback_url:
        attrs += f' statusCallbackUrl="{escape(status_callback_url)}" statusCallbackMethod="POST"'
    return f'<?xml version="1.0" encoding="UTF-8"?><Response><Stream {attrs}>{escape(ws_url)}</Stream></Response>'


def hangup_xml() -> str:
    return '<?xml version="1.0" encoding="UTF-8"?><Response><Hangup/></Response>'


def ws_url(public_base_url: str, path: str) -> str:
    base = public_base_url.rstrip("/")
    return ("wss://" + base[len("https://") :] if base.startswith("https://") else base) + quote(path)
