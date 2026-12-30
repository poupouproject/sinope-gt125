"""Print the notes of the version in manifest.json, taken from CHANGELOG.md.

Fail if they are missing, or if the tag given is not the one of this version.
"""

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).parents[1]


def main() -> None:
    """Check the version, then print its notes."""
    manifest = ROOT / "custom_components" / "sinope" / "manifest.json"
    version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
    if len(sys.argv) > 1 and sys.argv[1] != f"v{version}":
        sys.exit(f"Tag {sys.argv[1]}, but manifest.json has {version}")
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    sections = re.split(r"^## (\S+).*\n", changelog, flags=re.MULTILINE)
    notes = dict(zip(sections[1::2], sections[2::2], strict=True)).get(version, "")
    if not notes.strip():
        sys.exit(f"CHANGELOG.md has no notes for {version}")
    print(notes.strip())


if __name__ == "__main__":
    main()
