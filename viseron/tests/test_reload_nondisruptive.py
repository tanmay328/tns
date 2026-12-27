"""Tests for non-disruptive camera/NVR hot-add reload (nvr + go2rtc)."""

from __future__ import annotations

from http import HTTPStatus
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tns.components.go2rtc import Go2RTC
from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT
from tns.config import diff_config
from tns.reload import SetupPlan, _get_changes, _handle_modified_components


def test_adding_nvr_camera_produces_identifier_change_not_component_reload() -> None:
    """Adding camera_3 to nvr must NOT trigger a component-level nvr reload."""
    old_config = {
        "ffmpeg": {
            "camera": {
                "camera_1": {"host": "1.1.1.1"},
                "camera_2": {"host": "1.1.1.2"},
            }
        },
        "nvr": {"camera_1": {}, "camera_2": {}},
    }
    new_config = {
        "ffmpeg": {
            "camera": {
                "camera_1": {"host": "1.1.1.1"},
                "camera_2": {"host": "1.1.1.2"},
                "camera_3": {"host": "1.1.1.3"},
            }
        },
        "nvr": {"camera_1": {}, "camera_2": {}, "camera_3": {}},
    }

    diff = diff_config(old_config, new_config)
    changes = _get_changes(diff)

    assert changes.components_to_reload == []
    assert changes.domains_to_reload == []
    id_tuples = {
        (c.component_name, c.domain, c.identifier)
        for c in changes.identifiers_to_reload
    }
    assert id_tuples == {
        ("ffmpeg", "camera", "camera_3"),
        ("nvr", "nvr", "camera_3"),
    }


def test_go2rtc_streams_change_hot_syncs_without_unload() -> None:
    """Adding a go2rtc stream calls sync_streams_live and skips unload_component."""
    old_config = {
        "go2rtc": {"streams": {"camera_1": ["rtsp://1.1.1.1/s1"]}},
    }
    new_config = {
        "go2rtc": {
            "streams": {
                "camera_1": ["rtsp://1.1.1.1/s1"],
                "camera_2": ["rtsp://1.1.1.2/s1"],
            }
        },
    }

    diff = diff_config(old_config, new_config)
    changes = _get_changes(diff)
    assert len(changes.components_to_reload) == 1

    fake_vis = MagicMock()
    fake_go2rtc = MagicMock()
    fake_go2rtc.sync_streams_live.return_value = True
    fake_vis.data = {GO2RTC_COMPONENT: fake_go2rtc}
    plan = SetupPlan()

    with patch("tns.reload.unload_component") as mock_unload:
        _handle_modified_components(fake_vis, changes, plan)

    fake_go2rtc.sync_streams_live.assert_called_once_with(new_config["go2rtc"])
    mock_unload.assert_not_called()
    assert GO2RTC_COMPONENT not in plan.components


def test_go2rtc_sync_streams_live_only_puts_new_and_deletes_removed() -> None:
    """Go2RTC.sync_streams_live updates only changed streams via HTTP API."""
    go2rtc = object.__new__(Go2RTC)
    go2rtc._config = {
        GO2RTC_COMPONENT: {
            "streams": {
                "cam_keep": ["rtsp://keep"],
                "cam_drop": ["rtsp://drop"],
            }
        }
    }
    go2rtc._lock = MagicMock()
    go2rtc._stopping = False
    proc = MagicMock()
    proc.poll.return_value = None
    go2rtc._process = proc

    ok_resp = MagicMock(status_code=HTTPStatus.OK)
    with (
        patch.object(go2rtc, "_create_config") as mock_create_cfg,
        patch.object(go2rtc, "_refresh_streams_cache") as mock_refresh,
        patch("tns.components.go2rtc.requests.put", return_value=ok_resp) as mock_put,
        patch(
            "tns.components.go2rtc.requests.delete", return_value=ok_resp
        ) as mock_del,
    ):
        result = go2rtc.sync_streams_live(
            {
                "streams": {
                    "cam_keep": ["rtsp://keep"],
                    "cam_new": ["rtsp://new"],
                }
            }
        )

    assert result is True
    mock_create_cfg.assert_called_once()
    mock_refresh.assert_called_once()
    mock_put.assert_called_once()
    assert ("name", "cam_new") in mock_put.call_args.kwargs["params"]
    assert ("src", "rtsp://new#timeout=15") in mock_put.call_args.kwargs["params"]
    mock_del.assert_called_once()
    assert mock_del.call_args.kwargs["params"] == {"src": "cam_drop"}


def test_reload_config_commits_new_config_before_apply_setup_plan() -> None:
    """_reload_config updates vis.config before _apply_setup_plan runs."""
    from tns.reload import ReloadChanges, _reload_config  # noqa: PLC0415

    vis = MagicMock()
    vis.data = {"loaded": {}, "loading": {}, "failed": {}}
    vis.config = {
        "ffmpeg": {"camera": {"cam1": {}}},
        "background_subtractor": {"motion_detector": {"cameras": {"cam1": {}}}},
    }

    new_config = {
        "ffmpeg": {"camera": {"cam1": {"recorder": {"continuous_recording": False}}}}
    }
    observed_configs: list[dict] = []

    def _set_config(cfg: dict) -> None:
        vis.config = cfg

    vis.set_config.side_effect = _set_config

    def _capture_plan_config(_vis, _new_cfg, _plan) -> None:
        observed_configs.append(_vis.config)

    diff = MagicMock()
    diff.has_changes = True
    changes = ReloadChanges()

    with (
        patch(
            "tns.reload._load_and_diff_config",
            return_value=(new_config, diff, changes),
        ),
        patch("tns.reload._check_default_component_changes", return_value=[]),
        patch("tns.reload._validate_config", return_value=[]),
        patch("tns.reload._handle_removed_components"),
        patch("tns.reload._handle_added_components"),
        patch("tns.reload._handle_modified_components"),
        patch("tns.reload._handle_modified_domains"),
        patch("tns.reload._handle_modified_identifiers"),
        patch("tns.reload._handle_cancelled_retries"),
        patch("tns.reload._apply_setup_plan", side_effect=_capture_plan_config),
    ):
        res = _reload_config(vis)

    assert res.success is True
    assert observed_configs == [new_config]
    assert "background_subtractor" not in observed_configs[0]


def test_unload_component_dispatches_setup_status_unloaded_event() -> None:
    """unload_component emits component/setup/unloaded/<name> after removal."""
    from tns.components import Component, unload_component  # noqa: PLC0415
    from tns.const import (  # noqa: PLC0415
        EVENT_COMPONENT_SETUP_STATUS,
        FAILED,
        LOADED,
    )

    vis = MagicMock()
    comp = Component(vis, "tns.components.ffmpeg", "ffmpeg", {})
    vis.data = {LOADED: {"ffmpeg": comp}, FAILED: {}}
    vis.states.entity_owner = {}
    vis.states.get_entities.return_value = {}

    dispatch_calls: list[tuple[str, str]] = []

    def _capture_dispatch(event_name, data, **_kwargs) -> None:
        assert "ffmpeg" not in vis.data[LOADED]
        dispatch_calls.append((event_name, data.state))

    vis.dispatch_event.side_effect = _capture_dispatch

    with patch.object(comp, "get_component", return_value=MagicMock(spec=[])):
        unload_component(vis, "ffmpeg")

    expected_event = EVENT_COMPONENT_SETUP_STATUS.format(
        status="unloaded",
        component="ffmpeg",
    )
    assert dispatch_calls == [(expected_event, "unloaded")]


def test_reload_does_not_requeue_cascaded_removed_components() -> None:
    """Removing ffmpeg+nvr+background_subtractor together skips domains_only setup."""
    from tns.reload import ReloadResult, _reload_config  # noqa: PLC0415

    old_config = {
        "storage": {},
        "ffmpeg": {"camera": {"cam_1": {"host": "1.2.3.4"}}},
        "background_subtractor": {"motion_detector": {"cameras": {"cam_1": {}}}},
        "nvr": {"cam_1": {}},
    }
    new_config = {"storage": {}}

    vis = MagicMock()
    vis.config = old_config
    vis.data = {"loaded": {}, "loading": {}, "failed": {}}
    vis.domain_registry.cancel_all_retries.return_value = [
        SimpleNamespace(domain="camera", identifier="cam_1", component_name="ffmpeg")
    ]
    vis.domain_registry.get_pending.return_value = []

    def _fake_unload(_vis_arg, name):
        if name == "ffmpeg":
            # Cascading camera unload also unloads nvr & background_subtractor.
            return {"background_subtractor", "nvr"}
        return set()

    setup_calls: list[tuple[set[str] | None, bool]] = []

    def _capture_setup(_vis, _cfg, *, domains_only=False, components=None, **_kwargs):
        if components:
            setup_calls.append((set(components), domains_only))

    with (
        patch("tns.reload.load_config", return_value=new_config),
        patch("tns.reload._validate_config", return_value=[]),
        patch("tns.reload.unload_component", side_effect=_fake_unload),
        patch("tns.reload.unload_domain_chain", return_value={"nvr"}),
        patch("tns.reload.setup_components", side_effect=_capture_setup),
        patch("tns.reload.setup_domains"),
    ):
        res: ReloadResult = _reload_config(vis)

    assert res.success is True
    assert setup_calls == []
