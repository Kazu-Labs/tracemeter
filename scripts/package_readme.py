"""Use the same guide on GitHub and PyPI, with installs pinned to the built version."""

from pathlib import Path

from hatchling.metadata.plugin.interface import MetadataHookInterface

ARCHIVE = " @ https://github.com/Kazu-Labs/tracemeter/archive/refs/heads/main.zip"


class PackageReadme(MetadataHookInterface):
    def update(self, metadata):
        source = (Path(self.root) / "README.md").read_text(encoding="utf-8")
        start, preview = source.split("<!-- preview-only -->")
        _, rest = preview.split("<!-- /preview-only -->\n\n")
        if start.count(ARCHIVE) != 2:
            raise ValueError("Check the pip and uvx install commands in README.md")
        metadata["readme"] = {
            "content-type": "text/markdown",
            "text": start.replace(ARCHIVE, f"=={metadata['version']}") + rest,
        }
