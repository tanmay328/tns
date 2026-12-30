"""Tests for checking a proof through the API."""

from __future__ import annotations

import base64
import json
import os
import tempfile
from typing import Any
from unittest.mock import MagicMock, patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tns.components.webserver.api.v1 import proof as proof_api
from tns.helpers import export_proof
from tns.helpers.export_proof import ReadProof, Verdict
from tnsv import write_tnsv
from tnsv.format import header_length

from tests.components.webserver.common import TestAppBaseAuth

CONTENT = {"camera": "Gate"}


class TestProofAPIHandler(TestAppBaseAuth):
    """Only the proof is sent, never the video."""

    def _check(self, text: str) -> Any:
        response = self.fetch_with_auth(
            "/api/v1/proof/check", method="POST", body=json.dumps({"proof": text})
        )
        assert response.code == 200
        return json.loads(response.body)

    def test_verdicts(self) -> None:
        """Details are only shown when the signature is right."""
        for verdict, content in (
            (Verdict.OWN, CONTENT),
            (Verdict.OTHER, CONTENT),
            (Verdict.CHANGED, {}),
            (Verdict.NO_PROOF, {}),
        ):
            proof = ReadProof(verdict, content, "AB CD" if content else "")
            with patch.object(proof_api, "read_proof", return_value=proof):
                answer = self._check("{}")
            details = {"key": "AB CD", "proof": CONTENT} if content else {}
            assert answer == {"verdict": verdict.value, **details}

    def test_not_a_proof(self) -> None:
        """A proof is small."""
        assert self._check("nonsense") == {"verdict": "no_proof"}
        assert self._check("x" * (proof_api.MAX_PROOF + 1)) == {"verdict": "no_proof"}

    def test_key(self) -> None:
        """Everybody who may watch recordings can compare the code of the key."""
        with (
            patch.object(proof_api, "own_key_code", MagicMock(return_value="AB CD")),
            patch.object(proof_api, "find_player_bundle", return_value=None),
        ):
            response = self.fetch_with_auth("/api/v1/proof")
        assert json.loads(response.body) == {"key": "AB CD", "player_available": False}
        with (
            patch.object(proof_api, "own_key_code", MagicMock(return_value="AB CD")),
            patch.object(proof_api, "find_player_bundle", return_value="somewhere"),
        ):
            response = self.fetch_with_auth("/api/v1/proof")
        assert json.loads(response.body)["player_available"] is True

    def _check_header(self, data: bytes) -> Any:
        response = self.fetch_with_auth(
            "/api/v1/proof/check",
            method="POST",
            body=json.dumps({"tns_video_header": base64.b64encode(data).decode()}),
        )
        assert response.code == 200
        return json.loads(response.body)

    def test_tns_video_header(self) -> None:
        """Only the header of a TNS Video file is sent; its key tells who made it."""
        own, other = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
        with tempfile.TemporaryDirectory() as folder:
            source = os.path.join(folder, "in.mkv")
            with open(source, "wb") as file:
                file.write(os.urandom(5000))
            headers = {}
            for name, key in (("own", own), ("other", other)):
                target = os.path.join(folder, f"{name}.tnsv")
                write_tnsv(source, target, {"camera": {"name": "Gate"}}, key)
                with open(target, "rb") as file:
                    start = file.read(14)
                    headers[name] = start + file.read(header_length(start) - 14)
        with patch.object(export_proof, "signing_key", return_value=own):
            mine = self._check_header(headers["own"])
            theirs = self._check_header(headers["other"])
            changed = self._check_header(headers["own"].replace(b"Gate", b"Gote"))
            nonsense = self._check_header(b"not a video")
        assert mine["verdict"] == "own"
        assert mine["proof"]["camera"] == {"name": "Gate"}
        assert mine["key"] == export_proof.key_code(own.public_key().public_bytes_raw())
        assert theirs["verdict"] == "other"
        assert changed == {"verdict": "changed"}
        assert nonsense == {"verdict": "no_proof"}
