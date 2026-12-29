"""Download the free AI models once. TNS itself never downloads any.

usage: python scripts/fetch_ai_models.py [folder]

Without a folder they go where TNS looks for them. The installer uses a folder of its own.
"""

from __future__ import annotations

import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "viseron"))

from tns.const import CONFIG_DIR  # noqa: E402
from tns.helpers.ai_models import MODELS, MODELS_FOLDER, file_sha256  # noqa: E402

LICENSE_URL = "https://www.apache.org/licenses/LICENSE-2.0.txt"
NOTICE = """The AI models in this folder were made by others and are used unchanged.
Their licence is the Apache License 2.0, see LICENSE-2.0.txt.

D-FINE nano and small: (c) the D-FINE authors, https://github.com/Peterande/D-FINE
RF-DETR nano and small: (c) Roboflow, https://github.com/roboflow/rf-detr
Converted to ONNX by onnx-community, https://huggingface.co/onnx-community
"""


def download(url: str, path: str) -> None:
    """Save a file. A download that breaks off leaves nothing behind."""
    part = f"{path}.part"
    request = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
    with (
        urllib.request.urlopen(request, timeout=60) as answer,
        open(part, "wb") as file,
    ):
        while piece := answer.read(1024 * 1024):
            file.write(piece)
    os.replace(part, path)


def main() -> int:
    """Download what is missing or wrong, and return how many failed."""
    folder = (
        os.path.abspath(sys.argv[1])
        if len(sys.argv) > 1
        else os.path.join(CONFIG_DIR, "models", MODELS_FOLDER)
    )
    os.makedirs(folder, exist_ok=True)
    failed = 0
    for model in MODELS:
        path = os.path.join(folder, model.filename)
        if os.path.isfile(path) and file_sha256(path) == model.sha256:
            print(f"{model.title}: there")
            continue
        try:
            download(model.url, path)
            if file_sha256(path) != model.sha256:
                os.remove(path)
                raise OSError("this is not the file that was tested")
            print(f"{model.title}: downloaded")
        except OSError as error:
            failed += 1
            print(f"{model.title}: failed, {error}")
    license_path = os.path.join(folder, "LICENSE-2.0.txt")
    if not os.path.isfile(license_path):
        try:
            download(LICENSE_URL, license_path)
        except OSError as error:
            failed += 1
            print(f"Licence: failed, {error}")
    with open(os.path.join(folder, "NOTICE.txt"), "w", encoding="utf-8") as file:
        file.write(NOTICE)
    print(f"Folder: {folder}")
    return failed


if __name__ == "__main__":
    sys.exit(main())
