"""Build the Claude Desktop extension, an MCP bundle (`.mcpb`).

The bundle holds the server's source and lock file. Claude Desktop provides uv
and Python, and installs the locked dependencies when the user installs it.

    uv run desktop-extension/build.py

The bundle is written to `dist/mcp-tailwindplus.mcpb`. Its name has no version,
so that the README can link to the newest release's bundle.
"""

import json
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXTENSION = ROOT / "desktop-extension"
BUNDLE = ROOT / "dist" / "mcp-tailwindplus.mcpb"

# These are unchanged, since uv refuses a lock file that does not match its project.
# The build of the package requires the README and the license.
PROJECT_FILES = ("LICENSE", "README.md", "pyproject.toml", "uv.lock")


def bundle_files() -> dict[str, bytes]:
    """Return the contents of the bundle's files by their path in the bundle."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    manifest = json.loads((EXTENSION / "manifest.json").read_text(encoding="utf-8"))
    manifest["version"] = project["project"]["version"]

    files = {
        "manifest.json": json.dumps(manifest, indent=2).encode(),
        "icon.png": (EXTENSION / "icon.png").read_bytes(),
    }
    for name in PROJECT_FILES:
        files[name] = (ROOT / name).read_bytes()
    for path in sorted((ROOT / "src" / "mcp_tailwindplus").rglob("*")):
        if path.suffix in {".py", ".md"}:
            files[path.relative_to(ROOT).as_posix()] = path.read_bytes()
    return files


def build(bundle: Path = BUNDLE) -> Path:
    """Write the bundle, and return its path."""
    bundle.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in bundle_files().items():
            archive.writestr(name, content)
    return bundle


if __name__ == "__main__":
    print(build())
