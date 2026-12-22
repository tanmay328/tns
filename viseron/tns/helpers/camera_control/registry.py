"""Adapter registry and the native short-GOP orchestrator.

Order of precedence for selecting an adapter:

1. Adapters claiming the brand/manufacturer hint (e.g. from ONVIF
   ``GetDeviceInformation``) are probed first. The hint never selects an
   adapter on its own: OEM brands ship firmware from different vendors.
2. Then every other registered adapter is probed in order; the first device
   that answers wins.
3. Otherwise the device is unsupported for native control and the caller falls
   back to ONVIF or the one-time operator guide.

The orchestrator writes the substream keyframe interval only (the live-view
freeze cure) unless bitrate is explicitly requested, skips channels that are
already optimal (no write storms on reconnect), refuses to guess when the
current frame rate is unknown, and read-back-verifies every write.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from tns.helpers.camera_control.base import (
    DEFAULT_CONTROL_TIMEOUT,
    DEFAULT_HTTP_PORT,
    CameraControlAdapter,
    ControlResult,
)
from tns.helpers.camera_control.dahua import DahuaControlAdapter
from tns.helpers.camera_control.hikvision import HikvisionControlAdapter
from tns.helpers.camera_control.uniview import UniviewControlAdapter
from tns.helpers.onvif_encoder import compute_recommended_substream_target

if TYPE_CHECKING:
    from collections.abc import Iterable

    from tns.helpers.camera_control.base import HttpTransport

LOGGER = logging.getLogger(__name__)

#: Registered native adapters, probed in this order. Add a vendor by appending
#: its adapter class here; nothing else in TNS needs to change.
ADAPTERS: tuple[type[CameraControlAdapter], ...] = (
    DahuaControlAdapter,
    HikvisionControlAdapter,
    UniviewControlAdapter,
)

OPERATOR_GUIDE = (
    "This device does not accept encoder changes from TNS. Set the Sub-Stream "
    "I-frame interval (GOP) to about 1 second (equal to its frame rate, e.g. "
    "15 at 15 fps) once in the device's local or web encoding menu; live view "
    "will then open in about a second."
)


def resolve_adapter(
    *,
    host: str,
    username: str = "",
    password: str = "",
    http_port: int = DEFAULT_HTTP_PORT,
    use_https: bool = False,
    brand: str | None = None,
    transport: HttpTransport | None = None,
    timeout: float = DEFAULT_CONTROL_TIMEOUT,
    adapters: Iterable[type[CameraControlAdapter]] = ADAPTERS,
) -> CameraControlAdapter | None:
    """Return a connected adapter for the device, or ``None`` if unsupported."""
    candidates = list(adapters)
    kwargs: dict[str, Any] = {
        "host": host,
        "username": username,
        "password": password,
        "http_port": http_port,
        "use_https": use_https,
        "transport": transport,
        "timeout": timeout,
    }

    # A brand hint only orders the probes: OEM brands (e.g. CP Plus) ship
    # recorders built on different vendors' firmware, so the hinted dialect can
    # be wrong and must not be trusted without the device answering it.
    if brand:
        candidates.sort(key=lambda adapter_cls: not adapter_cls.matches_brand(brand))

    for adapter_cls in candidates:
        adapter = adapter_cls(**kwargs)
        if adapter.probe():
            return adapter
    return None


def _plan_channel(
    adapter: CameraControlAdapter,
    channel: int,
    *,
    target_gop_seconds: float,
    include_bitrate: bool,
    max_bitrate_kbps: int,
) -> tuple[ControlResult | None, dict[str, int], dict[str, Any] | None]:
    """Read a channel and decide what (if anything) to write.

    Returns ``(early_result, writes, before)``; ``early_result`` is set when the
    channel needs no write (or cannot be planned safely).
    """
    before_state = adapter.get_substream_encoding(channel)
    if before_state is None:
        return (
            ControlResult(
                ok=False,
                channel=channel,
                outcome="read_failed",
                error_code="substream_not_readable",
                error="Could not read this channel's substream encoder settings.",
            ),
            {},
            None,
        )

    before = before_state.as_encoder_dict()
    if not before_state.fps or before_state.fps <= 0:
        return (
            ControlResult(
                ok=False,
                channel=channel,
                outcome="insufficient_state",
                error_code="unknown_frame_rate",
                error="Substream frame rate is unknown; refusing to guess a GOP.",
                before=before,
            ),
            {},
            before,
        )

    target = compute_recommended_substream_target(
        before,
        target_gop_seconds=target_gop_seconds,
        max_bitrate_kbps=max_bitrate_kbps,
    )
    writes: dict[str, int] = {}
    if target["gov_length"] and target["gov_length"] != before_state.gop:
        writes["gop"] = int(target["gov_length"])
    if (
        include_bitrate
        and target["bitrate_kbps"]
        and target["bitrate_kbps"] != before_state.bitrate_kbps
    ):
        writes["bitrate_kbps"] = int(target["bitrate_kbps"])

    if not writes:
        return (
            ControlResult(
                ok=True,
                channel=channel,
                outcome="already_optimal",
                before=before,
                after=before,
                verified=True,
            ),
            {},
            before,
        )
    return None, writes, before


def apply_short_gop_native(
    *,
    host: str,
    channels: Iterable[int] | None = None,
    username: str = "",
    password: str = "",
    http_port: int = DEFAULT_HTTP_PORT,
    use_https: bool = False,
    brand: str | None = None,
    target_gop_seconds: float = 1.0,
    include_bitrate: bool = False,
    max_bitrate_kbps: int = 384,
    transport: HttpTransport | None = None,
    timeout: float = DEFAULT_CONTROL_TIMEOUT,
    adapters: Iterable[type[CameraControlAdapter]] = ADAPTERS,
) -> dict[str, Any]:
    """Set a short substream GOP through the device's native API.

    ``channels`` omitted means every channel the device itself reports (device
    truth, never inferred from RTSP paths). Each channel is handled in
    isolation: one channel failing never stops the others. Returns a
    JSON-serializable summary; ``supported`` is False (with an operator guide)
    when no native adapter answers, so the caller can fall back to ONVIF.
    """
    adapter = resolve_adapter(
        host=host,
        username=username,
        password=password,
        http_port=http_port,
        use_https=use_https,
        brand=brand,
        transport=transport,
        timeout=timeout,
        adapters=adapters,
    )
    if adapter is None:
        return {
            "host": host,
            "supported": False,
            "adapter": None,
            "guidance": OPERATOR_GUIDE,
            "updated_count": 0,
            "skipped_count": 0,
            "failed_count": 0,
            "results": [],
        }

    if channels is None:
        channel_list = adapter.list_channels()
    else:
        channel_list = sorted({int(ch) for ch in channels if int(ch) > 0})

    results: list[ControlResult] = []
    for channel in channel_list:
        try:
            early, writes, before = _plan_channel(
                adapter,
                channel,
                target_gop_seconds=target_gop_seconds,
                include_bitrate=include_bitrate,
                max_bitrate_kbps=max_bitrate_kbps,
            )
            if early is not None:
                results.append(early)
                continue

            accepted = adapter.set_substream_encoding(channel, **writes)
            if not accepted:
                results.append(
                    ControlResult(
                        ok=False,
                        channel=channel,
                        outcome="write_rejected",
                        error_code="device_rejected_write",
                        error=OPERATOR_GUIDE,
                        before=before,
                        applied=writes,
                    )
                )
                continue

            after_state = adapter.get_substream_encoding(channel)
            after = after_state.as_encoder_dict() if after_state else None
            verified = bool(
                after_state is not None
                and all(
                    getattr(after_state, field_name) == value
                    for field_name, value in writes.items()
                )
            )
            results.append(
                ControlResult(
                    ok=verified,
                    channel=channel,
                    outcome="applied" if verified else "not_persisted",
                    error_code=None if verified else "readback_mismatch",
                    error=(
                        None
                        if verified
                        else "The device accepted the change but did not keep it."
                    ),
                    before=before,
                    after=after,
                    applied=writes,
                    verified=verified,
                )
            )
        except Exception as err:  # noqa: BLE001 - per-channel fault isolation
            LOGGER.warning(
                "Native GOP update failed on %s channel %s: %s", host, channel, err
            )
            results.append(
                ControlResult(
                    ok=False,
                    channel=channel,
                    outcome="error",
                    error_code="native_control_error",
                    error=str(err),
                )
            )

    return {
        "host": host,
        "supported": True,
        "adapter": adapter.adapter_id,
        "guidance": None,
        "updated_count": sum(1 for r in results if r.outcome == "applied"),
        "skipped_count": sum(1 for r in results if r.outcome == "already_optimal"),
        "failed_count": sum(1 for r in results if not r.ok),
        "results": [r.to_dict() for r in results],
    }
