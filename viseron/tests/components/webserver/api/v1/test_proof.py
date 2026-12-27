"""Tests for checking a proof through the API."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import MagicMock, patch

from tns.components.webserver.api.v1 import proof as proof_api
from tns.helpers.export_proof import ReadProof, Verdict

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
        with patch.object(proof_api, "own_key_code", MagicMock(return_value="AB CD")):
            response = self.fetch_with_auth("/api/v1/proof")
        assert json.loads(response.body) == {"key": "AB CD"}
