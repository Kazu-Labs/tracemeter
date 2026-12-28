"""Serve the matching ESM client without a second package registry or a Git checkout."""

import io
import tarfile
from pathlib import Path


def node_package() -> bytes:
    package = Path(__file__).resolve().parents[1]
    directory = package / "node_sdk"
    # Editable installs load the Python sources directly.
    if not directory.is_dir() and package.parent.name == "src":
        directory = package.parent.parent / "sdk" / "js"
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        for name in ("package.json", "index.js", "index.d.ts", "README.md"):
            data = (directory / name).read_bytes()
            entry = tarfile.TarInfo("package/" + name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return output.getvalue()
