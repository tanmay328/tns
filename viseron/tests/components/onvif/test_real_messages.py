"""Tests with the messages of a device, read by the real ONVIF library."""

from __future__ import annotations

import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING

import pytest
from onvif import ONVIFClient

from tns.components.onvif.events import TopicTextPlugin, _extract_notification_fields

if TYPE_CHECKING:
    from collections.abc import Iterator

_WSDL = "http://www.onvif.org/ver10"
_NAMESPACES = (
    'xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
    f'xmlns:tds="{_WSDL}/device/wsdl" xmlns:tt="{_WSDL}/schema" '
    f'xmlns:tev="{_WSDL}/events/wsdl" xmlns:tns1="{_WSDL}/topics" '
    'xmlns:wsnt="http://docs.oasis-open.org/wsn/b-2" '
    'xmlns:wsa5="http://www.w3.org/2005/08/addressing"'
)
_TIMES = (
    "<{0}:CurrentTime>2026-01-01T00:00:00Z</{0}:CurrentTime>"
    "<{0}:TerminationTime>2026-01-01T00:01:00Z</{0}:TerminationTime>"
)


def _service(name: str) -> str:
    return (
        f"<tds:Service><tds:Namespace>{_WSDL}/{name}/wsdl</tds:Namespace>"
        f"<tds:XAddr>{{url}}/{name}</tds:XAddr><tds:Version><tt:Major>2</tt:Major>"
        "<tt:Minor>6</tt:Minor></tds:Version></tds:Service>"
    )


def _event(topic: str, source: str, name: str, value: str) -> str:
    return (
        "<wsnt:NotificationMessage>"
        f'<wsnt:Topic Dialect="{_WSDL}/tev/topicExpression/ConcreteSet">'
        f"\n {topic} </wsnt:Topic><wsnt:Message>"
        '<tt:Message UtcTime="2026-01-01T00:00:00Z" PropertyOperation="Changed">'
        f'<tt:Source><tt:SimpleItem Name="Source" Value="{source}"/></tt:Source>'
        f'<tt:Data><tt:SimpleItem Name="{name}" Value="{value}"/></tt:Data>'
        "</tt:Message></wsnt:Message></wsnt:NotificationMessage>"
    )


_ANSWERS = {
    "GetServices": (
        f"<tds:GetServicesResponse>{_service('device')}{_service('events')}"
        "</tds:GetServicesResponse>"
    ),
    "CreatePullPointSubscription": (
        "<tev:CreatePullPointSubscriptionResponse><tev:SubscriptionReference>"
        "<wsa5:Address>{url}/subscription</wsa5:Address></tev:SubscriptionReference>"
        f"{_TIMES.format('wsnt')}</tev:CreatePullPointSubscriptionResponse>"
    ),
    "PullMessages": (
        "<tev:PullMessagesResponse>"
        + _TIMES.format("tev")
        + _event("tns1:VideoSource/MotionAlarm", "VideoSource_3", "State", "true")
        + _event(
            "tns1:RuleEngine/CellMotionDetector/Motion", "00100", "IsMotion", "false"
        )
        + _event("tns1:Device/Trigger/DigitalInput", "1", "LogicalState", "true")
        + "</tev:PullMessagesResponse>"
    ),
}


class _Device(BaseHTTPRequestHandler):
    def log_message(self, *_args: object) -> None:
        """Stay quiet."""

    def do_POST(self) -> None:
        """Answer one SOAP request."""
        request = self.rfile.read(int(self.headers["Content-Length"])).decode()
        operation = re.search(r"Body[^>]*>\s*<(?:\w+:)?(\w+)", request)
        assert operation is not None
        url = "http://{}:{}".format(*self.server.server_address[:2])
        body = _ANSWERS[operation.group(1)].replace("{url}", url)
        answer = (
            f"<s:Envelope {_NAMESPACES}><s:Body>{body}</s:Body></s:Envelope>".encode()
        )
        self.send_response(200)
        self.send_header("Content-Type", "application/soap+xml")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)


@pytest.fixture(name="port")
def fixture_port() -> Iterator[int]:
    """Return the port of a device on this PC."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Device)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def test_motion_events_of_a_device(port: int) -> None:
    """The library drops what an event is about, unless it is kept."""
    client = ONVIFClient("127.0.0.1", port, "", "", plugins=[TopicTextPlugin()])
    reference = client.events().CreatePullPointSubscription(
        InitialTerminationTime="PT60S"
    )
    answer = client.pullpoint(reference).PullMessages(Timeout="PT5S", MessageLimit=9)
    found = [_extract_notification_fields(item) for item in answer.NotificationMessage]
    assert found == [
        ("videosource/motionalarm", ["VideoSource_3"], True),
        ("ruleengine/cellmotiondetector/motion", ["00100"], False),
        (None, [], None),
    ]
