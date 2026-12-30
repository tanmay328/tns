"""A camera that sends what go2rtc can not serve, for example MPEG-4.

usage: python rtsp_camera.py port folder inputs... -- codecs...

The first input is the picture, the second one the sound. FFmpeg can send a stream, but
it can not wait for somebody who asks for it.
"""

from __future__ import annotations

import os
import re
import socket
import socketserver
import struct
import subprocess as sp
import sys
import threading


class Camera(socketserver.ThreadingTCPServer):
    """Pass the packets of FFmpeg on to everybody who watches."""

    daemon_threads = True

    def __init__(self, port: int, folder: str, arguments: list[str]) -> None:
        super().__init__(("127.0.0.1", port), Viewer)
        self.watchers: list[Viewer] = []
        self.sdp_path = os.path.join(folder, f"camera-{port}.sdp")
        split = arguments.index("--")
        inputs, codecs = arguments[:split], arguments[split + 1 :]
        command = ["ffmpeg", "-v", "error", "-y", *inputs, "-sdp_file", self.sdp_path]
        for track in range(2):
            packets = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            packets.bind(("127.0.0.1", 0))
            address = f"rtp://127.0.0.1:{packets.getsockname()[1]}?pkt_size=1300"
            command += ["-map", f"{track}:0", *codecs, "-f", "rtp", address]
            threading.Thread(
                target=self._pass_on, args=(packets, track), daemon=True
            ).start()
        self.ffmpeg = sp.Popen(command, stdin=sp.DEVNULL)

    def _pass_on(self, packets: socket.socket, track: int) -> None:
        while True:
            packet = packets.recv(65535)
            head = struct.pack(">cBH", b"$", 2 * track, len(packet))
            for viewer in list(self.watchers):
                viewer.send(head + packet)

    def sdp(self) -> str:
        """Return the description of the streams, with a name for each."""
        with open(self.sdp_path, encoding="utf-8") as file:
            head, *tracks = re.split(r"(?m)^(?=m=)", file.read())
        named = [
            re.sub(r"^(m=\w+) \d+", r"\1 0", track).rstrip()
            + f"\na=control:track{number}\n"
            for number, track in enumerate(tracks)
        ]
        return re.sub(r"[\r\n]+", "\r\n", head + "".join(named))


class Viewer(socketserver.StreamRequestHandler):
    """Somebody who asked for the stream."""

    server: Camera

    def send(self, data: bytes) -> None:
        """Send, and forget who does not listen any more."""
        try:
            self.connection.sendall(data)
        except OSError:
            self._leave()

    def _leave(self) -> None:
        if self in self.server.watchers:
            self.server.watchers.remove(self)

    def handle(self) -> None:
        """Answer the few requests that a player sends."""
        while line := self._next_line():
            method, url, _version = line.split()
            headers = {}
            while header := self.rfile.readline().decode().strip():
                name, _, value = header.partition(":")
                headers[name.lower()] = value.strip()
            self.rfile.read(int(headers.get("content-length", 0)))
            more, body = "", ""
            if method == "OPTIONS":
                more = "Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN\r\n"
            elif method == "DESCRIBE":
                body = self.server.sdp()
                more = f"Content-Base: {url}/\r\nContent-Type: application/sdp\r\n"
                more += f"Content-Length: {len(body)}\r\n"
            elif method == "SETUP":
                more = f"Transport: {headers['transport']}\r\n"
            self.send(
                f"RTSP/1.0 200 OK\r\nCSeq: {headers['cseq']}\r\nSession: 1\r\n"
                f"{more}\r\n{body}".encode()
            )
            if method == "PLAY":
                self.server.watchers.append(self)
            if method == "TEARDOWN":
                return

    def _next_line(self) -> str:
        """Return the next request, and skip the reports of the player."""
        try:
            while (start := self.rfile.read(1)) == b"$":
                _channel, length = struct.unpack(">BH", self.rfile.read(3))
                self.rfile.read(length)
            return (start + self.rfile.readline()).decode().strip()
        except (OSError, struct.error):
            return ""

    def finish(self) -> None:
        """Forget a player that is gone."""
        self._leave()
        super().finish()


if __name__ == "__main__":
    camera = Camera(int(sys.argv[1]), sys.argv[2], sys.argv[3:])
    try:
        camera.serve_forever()
    finally:
        camera.ffmpeg.kill()
