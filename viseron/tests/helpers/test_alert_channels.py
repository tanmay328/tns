"""Tests for sending alerts with the notification components."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from tns.components.discord import DiscordNotifier
from tns.components.gotify import GotifyEventNotifier
from tns.components.mqtt import MQTT
from tns.components.telegram import TelegramEventNotifier

TITLE = "Gate offline"
TEXT = "No video arrives from Gate."
ALERT = {"kind": "camera_offline", "cameras": ["gate"]}


def test_gotify() -> None:
    """Title and text have places of their own."""
    notifier = MagicMock()
    GotifyEventNotifier.send_alert(notifier, TITLE, TEXT, ALERT)
    notifier._send_gotify_message.assert_called_once_with(TITLE, TEXT)


def test_discord() -> None:
    """It goes to the channel for all cameras."""
    notifier = MagicMock()
    DiscordNotifier.send_alert(notifier, TITLE, TEXT, ALERT)
    notifier._send_discord_message.assert_called_once_with(f"**{TITLE}**\n{TEXT}", "")


def test_telegram() -> None:
    """One chat that does not work does not keep the others from getting it."""
    error = type("TelegramError", (Exception,), {})
    bot = MagicMock(send_message=AsyncMock(side_effect=[error, None]))
    notifier = SimpleNamespace(_bot=bot, _chat_ids=[1, 2], _tg={"TelegramError": error})
    asyncio.run(TelegramEventNotifier._send_alert(notifier, TEXT))
    calls = bot.send_message.call_args_list
    assert [call.kwargs["chat_id"] for call in calls] == [1, 2]


def test_mqtt() -> None:
    """Other programs get everything as JSON."""
    client = MagicMock(base_topic="tns")
    MQTT.send_alert(client, TITLE, TEXT, ALERT)
    (payload,) = client.publish.call_args.args
    assert payload.topic == "tns/alerts"
    assert json.loads(payload.payload) == {**ALERT, "title": TITLE, "message": TEXT}
