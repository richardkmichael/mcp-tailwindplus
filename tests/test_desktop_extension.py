import importlib.util
import json
import tomllib
import zipfile
from pathlib import Path

import pytest
from fastmcp import Client

from mcp_tailwindplus.server import create_server
from mcp_tailwindplus.tailwind_plus import TailwindPlus

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def bundle(tmp_path):
    """The built bundle, opened for reading."""
    spec = importlib.util.spec_from_file_location(
        "build_desktop_extension", ROOT / "desktop-extension" / "build.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with zipfile.ZipFile(module.build(tmp_path / "test.mcpb")) as archive:
        yield archive


@pytest.fixture
def manifest(bundle):
    return json.loads(bundle.read("manifest.json"))


def test_bundle_has_the_version_of_the_project(bundle, manifest):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert manifest["version"] == project["project"]["version"]


def test_bundle_has_every_file_of_the_package(bundle):
    package = ROOT / "src" / "mcp_tailwindplus"
    expected = {
        path.relative_to(ROOT).as_posix()
        for path in package.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    assert expected <= set(bundle.namelist())


def test_bundle_has_the_project_files_unchanged(bundle):
    for name in ("pyproject.toml", "uv.lock"):
        assert bundle.read(name) == (ROOT / name).read_bytes()


def test_manifest_names_files_in_the_bundle(bundle, manifest):
    names = bundle.namelist()
    assert manifest["icon"] in names
    assert manifest["server"]["entry_point"] in names


def test_unset_data_file_is_passed_as_empty(manifest):
    """Claude Desktop passes an unset setting on as its placeholder, unless it
    has a default and is only part of an argument."""
    assert manifest["user_config"]["data_file"]["default"] == ""
    args = manifest["server"]["mcp_config"]["args"]
    assert "--tailwindplus-data=${user_config.data_file}" in args


async def test_manifest_lists_the_tools_of_the_server(manifest, tmp_path):
    snippet = {
        "code": "<nav></nav>",
        "language": "html",
        "mode": "light",
        "name": "html",
        "preview": "<nav></nav>",
        "supportsDarkMode": False,
        "version": 4,
    }
    component = {"name": "Simple", "snippets": [snippet]}
    data = {
        "version": "test",
        "downloaded_at": "2025-07-15T00:00:00.000Z",
        "component_count": 1,
        "download_duration": "1.0s",
        "downloader_version": "3.0.0",
        "tailwindplus": {
            "Application UI": {"Navigation": {"Navbars": {"Simple": component}}}
        },
    }
    data_file = tmp_path / "data.json"
    data_file.write_text(json.dumps(data), encoding="utf-8")
    server = create_server(TailwindPlus(data_file, cache_dir=str(tmp_path)))
    async with Client(server) as client:
        tools = {tool.name for tool in await client.list_tools()}
    assert {tool["name"] for tool in manifest["tools"]} == tools
