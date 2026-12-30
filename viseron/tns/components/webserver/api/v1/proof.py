"""API handler for checking the proof of a downloaded video."""

from __future__ import annotations

import base64
import binascii
from typing import Any, Final

import voluptuous as vol

from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.permissions import PLAYBACK_VIEW
from tns.helpers.export_proof import (
    ReadProof,
    Verdict,
    own_key_code,
    read_proof,
    read_tns_video_header,
)
from tns.helpers.platform import find_player_bundle

MAX_PROOF: Final = 1024 * 1024
# The header of a TNS Video file is never longer; its video is checked in TNS Player
MAX_TNS_VIDEO_HEADER: Final = 4 * 1024 * 1024 + 14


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
            "json_body_schema": vol.Any(
                vol.Schema({vol.Required("proof"): str}),
                vol.Schema({vol.Required("tns_video_header"): str}),
            ),
        },
    ]

    async def get_key(self) -> None:
        """Return the code of the key that this TNS signs with."""
        await self.response_success(
            response={
                "key": await self.run_in_executor(own_key_code, self._vis),
                "player_available": await self.run_in_executor(find_player_bundle)
                is not None,
            }
        )

    async def post_check(self) -> None:
        """Say if a proof was changed, and who signed it."""
        if "tns_video_header" in self.json_body:
            proof = await self.run_in_executor(
                self._read_header, self.json_body["tns_video_header"]
            )
        else:
            # Nothing that is longer comes from TNS
            text = self.json_body["proof"][: MAX_PROOF + 1]
            proof = await self.run_in_executor(
                read_proof, self._vis, text if len(text) <= MAX_PROOF else ""
            )
        answer: dict[str, Any] = {"verdict": proof.verdict.value}
        if proof.content:
            answer |= {"key": proof.key, "proof": proof.content}
        await self.response_success(response=answer)

    def _read_header(self, encoded: str) -> ReadProof:
        """Check the start of a TNS Video file, which the page sends in base64."""
        if len(encoded) > MAX_TNS_VIDEO_HEADER * 4 // 3 + 4:
            return ReadProof(Verdict.NO_PROOF, {})
        try:
            data = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            return ReadProof(Verdict.NO_PROOF, {})
        return read_tns_video_header(self._vis, data)
