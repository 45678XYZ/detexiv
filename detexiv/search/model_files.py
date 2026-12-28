"""Download the model for search by meaning, unless a folder already has it.

It is mdbr-leaf-ir by MongoDB Research, which is available under the Apache-2.0 license:
https://huggingface.co/MongoDB/mdbr-leaf-ir

The Dockerfile runs this file before it installs any packages:

    python model_files.py FOLDER
"""

import sys
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

REVISION = "4262131b32c3182bd06e67e92ae69d7bd66e0c5c"
ADDRESS = f"https://huggingface.co/MongoDB/mdbr-leaf-ir/resolve/{REVISION}"

# The names of the files and their checksums. The model also comes with numbers of 32
# bits instead of 16, but those files are twice as large and not better.
FILES = {
    "onnx/model_fp16.onnx": (
        "fc5500b7995c736f56b12329d38f8efc376a35532cdf359a07f5e5e3b1c1210a"
    ),
    "onnx/model_fp16.onnx_data": (
        "e90acb605423040c7cf94d085a6bd9747af654e44081979a33e9fd3e57e67a9d"
    ),
    "tokenizer.json": (
        "da0e79933b9ed51798a3ae27893d3c5fa4a201126cef75586296df9b4d2c62a0"
    ),
}


def download(folder: Path) -> None:
    """Make sure that a folder contains the right version of all files."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, checksum in FILES.items():
        copy = folder / Path(name).name
        if copy.exists() and sha256(copy.read_bytes()).hexdigest() == checksum:
            continue
        with urlopen(f"{ADDRESS}/{name}", timeout=60) as response:
            content = response.read()
        if sha256(content).hexdigest() != checksum:
            raise ValueError(f"{name} is not the file that this version needs.")
        copy.write_bytes(content)


if __name__ == "__main__":
    download(Path(sys.argv[1]))
