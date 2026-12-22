"""Transport + adapter contracts for native camera/NVR control.

The HTTP transport is a plain callable so adapters never bind to a specific
client library and unit tests inject synthetic devices. The production default
uses ``requests`` with HTTP Digest (what Dahua/CP-Plus CGI and Hikvision ISAPI
require) when it is installed, and degrades to a clear error otherwise.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, Protocol

import requests
from requests.auth import HTTPDigestAuth

if TYPE_CHECKING:
    from collections.abc import Mapping

LOGGER = logging.getLogger(__name__)

DEFAULT_HTTP_PORT = 80
DEFAULT_CONTROL_TIMEOUT = 8.0


@dataclass(slots=True)
class HttpResponse:
    """Minimal HTTP response surface the adapters rely on."""

    status_code: int
    text: str = ""

    @property
    def ok(self) -> bool:
        """Return True for a 2xx status."""
        return HTTPStatus.OK <= self.status_code < HTTPStatus.MULTIPLE_CHOICES


class HttpTransport(Protocol):
    """A callable that performs one authenticated HTTP request.

    Implementations must never raise for an HTTP error status (return the
    response instead); they may raise only for transport failures (connection
    refused/reset/timeout), which adapters translate into a failed result.
    """

    def __call__(
        self,
        method: str,
        url: str,
        *,
        username: str,
        password: str,
        timeout: float,
        data: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        """Perform the request and return an :class:`HttpResponse`."""
        ...


@dataclass(slots=True)
class SubstreamEncoding:
    """Normalized substream encoder state read back from a device channel."""

    channel: int
    fps: int | None = None
    gop: int | None = None
    bitrate_kbps: int | None = None
    width: int | None = None
    height: int | None = None
    codec: str | None = None

    def keyframe_interval_sec(self) -> float | None:
        """Return the keyframe interval in seconds, if fps and gop are known."""
        if self.gop and self.fps and self.fps > 0:
            return round(self.gop / self.fps, 2)
        return None

    def as_encoder_dict(self) -> dict[str, Any]:
        """Shape this state like an ``onvif_encoder`` record for GOP math reuse.

        Lets :func:`tns.helpers.onvif_encoder.compute_recommended_substream_target`
        do the vendor-clamped target computation, so the clamp/target logic is
        single-sourced across the ONVIF and native-API paths.
        """
        return {
            "stream_role": "sub",
            "fps": self.fps,
            "bitrate_kbps": self.bitrate_kbps,
            "gov_length": self.gop,
            "width": self.width,
            "height": self.height,
            "options": {},
        }


@dataclass(slots=True)
class ControlResult:
    """Structured outcome of a native control operation (per channel)."""

    ok: bool
    channel: int | None = None
    outcome: str = ""
    error_code: str | None = None
    error: str | None = None
    before: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    applied: dict[str, Any] = field(default_factory=dict)
    verified: bool | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable view."""
        return {
            "ok": self.ok,
            "channel": self.channel,
            "outcome": self.outcome,
            "error_code": self.error_code,
            "error": self.error,
            "before": self.before,
            "after": self.after,
            "applied": self.applied,
            "verified": self.verified,
        }


class CameraControlAdapter:
    """Base vendor adapter. Subclasses implement the native HTTP dialect.

    An adapter is stateless apart from its connection parameters; it is given a
    transport so it never imports an HTTP library directly.
    """

    #: Lowercased manufacturer/brand tokens this adapter claims.
    brand_tokens: tuple[str, ...] = ()
    #: Short, stable adapter id surfaced in results and logs.
    adapter_id: str = "generic"

    def __init__(
        self,
        *,
        host: str,
        username: str = "",
        password: str = "",
        http_port: int = DEFAULT_HTTP_PORT,
        use_https: bool = False,
        transport: HttpTransport | None = None,
        timeout: float = DEFAULT_CONTROL_TIMEOUT,
    ) -> None:
        self.host = host
        self.username = username
        self.password = password
        self.http_port = int(http_port) if http_port else DEFAULT_HTTP_PORT
        self.use_https = bool(use_https)
        self.timeout = float(timeout)
        self._transport = transport or default_http_transport

    @classmethod
    def matches_brand(cls, brand: str | None) -> bool:
        """Return True when a manufacturer/brand string claims this adapter."""
        if not brand:
            return False
        low = brand.strip().lower()
        return any(token in low for token in cls.brand_tokens)

    def base_url(self) -> str:
        """Return the device HTTP base URL (native API port, not RTSP/ONVIF)."""
        scheme = "https" if self.use_https else "http"
        return f"{scheme}://{self.host}:{self.http_port}"

    def _request(
        self,
        method: str,
        path: str,
        *,
        data: str | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        url = f"{self.base_url()}{path}"
        return self._transport(
            method,
            url,
            username=self.username,
            password=self.password,
            timeout=self.timeout,
            data=data,
            headers=headers,
        )

    # --- contract ---------------------------------------------------------

    def probe(self) -> bool:
        """Return True when the device answers this adapter's native API.

        Used for brand auto-detection when no manufacturer string is known.
        """
        raise NotImplementedError

    def list_channels(self) -> list[int]:
        """Return the 1-based channels the device reports a substream for."""
        raise NotImplementedError

    def get_substream_encoding(self, channel: int) -> SubstreamEncoding | None:
        """Read back the substream encoder state for a 1-based channel."""
        raise NotImplementedError

    def set_substream_encoding(
        self,
        channel: int,
        *,
        gop: int | None = None,
        fps: int | None = None,
        bitrate_kbps: int | None = None,
    ) -> bool:
        """Write substream encoder fields for a 1-based channel.

        Returns True when the device accepted the write (before read-back
        verification, which the orchestrator performs separately).
        """
        raise NotImplementedError


def default_http_transport(
    method: str,
    url: str,
    *,
    username: str,
    password: str,
    timeout: float,
    data: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> HttpResponse:
    """Production transport using ``requests`` + HTTP Digest auth.

    Never raises on an HTTP error status (returns the response). Raises only on
    transport failure, so callers see connection problems distinctly from a
    device that answered with an error body.
    """
    auth = HTTPDigestAuth(username, password) if (username or password) else None
    resp = requests.request(
        method.upper(),
        url,
        auth=auth,
        timeout=timeout,
        data=data,
        headers=dict(headers) if headers else None,
        verify=False,  # noqa: S501 - LAN devices use self-signed certs
    )
    return HttpResponse(status_code=resp.status_code, text=resp.text or "")
