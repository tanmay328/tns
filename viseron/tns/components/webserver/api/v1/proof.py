"""API handler for checking the proof of a downloaded video."""

from __future__ import annotations

from typing import Any, Final

import voluptuous as vol

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.permissions import PLAYBACK_VIEW
from tns.helpers.export_proof import own_key_code, read_proof

MAX_PROOF: Final = 1024 * 1024


class ProofAPIHandler(BaseAPIHandler):
    """Handler for proofs.

    The page calculates the fingerprint of the video itself and compares it with the
    one in the proof, so the video stays where it is and can be of any size.
    """

    routes = [
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": r"/proof",
            "supported_methods": ["GET"],
            "method": "get_key",
        },
        {
            "requires_permission": [PLAYBACK_VIEW],
            "path_pattern": r"/proof/check",
            "supported_methods": ["POST"],
            "method": "post_check",
            "json_body_schema": vol.Schema({vol.Required("proof"): str}),
        },
    ]

    async def get_key(self) -> None:
        """Return the code of the key that this TNS signs with."""
        await self.response_success(
            response={"key": await self.run_in_executor(own_key_code, self._vis)}
        )

    async def post_check(self) -> None:
        """Say if a proof was changed, and who signed it."""
        # Nothing that is longer comes from TNS
        text = self.json_body["proof"][: MAX_PROOF + 1]
        proof = await self.run_in_executor(
            read_proof, self._vis, text if len(text) <= MAX_PROOF else ""
        )
        answer: dict[str, Any] = {"verdict": proof.verdict.value}
        if proof.content:
            answer |= {"key": proof.key, "proof": proof.content}
        await self.response_success(response=answer)
