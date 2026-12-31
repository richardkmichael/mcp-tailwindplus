import argparse
import asyncio
import http.client
import json
import os
import socket
import subprocess
import sys
import time

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

import mcp_tailwindplus
from mcp_tailwindplus import (
    _DOWNLOAD_LOGIN_VARIABLES,
    FRAMEWORK_CHOICES,
    _default_data_file,
    _missing_data_file_message,
    _project_setting,
)
from mcp_tailwindplus.tailwind_plus import Framework


@pytest.fixture(autouse=True)
def isolated_cache_dir(tmp_path, monkeypatch):
    """Keep the CLI's cache, which is in the user's cache directory, out of the
    real one, on macOS through HOME, on Linux through XDG_CACHE_HOME, and on
    Windows through platformdirs' override of the local application data
    folder."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    for name in ("MCP_TAILWINDPLUS_DATA", *_DOWNLOAD_LOGIN_VARIABLES):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("WIN_PD_OVERRIDE_LOCAL_APPDATA", str(tmp_path / "appdata"))


def _run_cli(*args, env=None):
    """Run the CLI entry point in a subprocess and capture its output."""
    return subprocess.run(
        [sys.executable, "-c", "from mcp_tailwindplus import main; main()", *args],
        env={**os.environ, **(env or {})},
        capture_output=True,
        text=True,
    )


@pytest.fixture
def old_downloader_data_file(tmp_path):
    """A valid JSON data file whose downloader version is too old, so constructing
    TailwindPlus raises inside main()'s try/except."""
    path = tmp_path / "old-data.json"
    path.write_text(
        json.dumps(
            {
                "version": "x",
                "downloaded_at": "x",
                "component_count": 0,
                "download_duration": "x",
                "downloader_version": "2.0.0",
                "tailwindplus": {},
            }
        )
    )
    return str(path)


def test_startup_error_is_concise_without_debug(old_downloader_data_file):
    """Without --debug, a startup failure prints a one-line message, no traceback."""
    result = _run_cli("--tailwindplus-data", old_downloader_data_file)

    assert result.returncode == 1
    assert "Error starting server" in result.stderr
    assert "downloader version" in result.stderr
    assert "Traceback" not in result.stderr


def test_startup_error_prints_traceback_with_debug(old_downloader_data_file):
    """With --debug, a startup failure prints the full traceback."""
    result = _run_cli("--debug", "--tailwindplus-data", old_downloader_data_file)

    assert result.returncode == 1
    assert "Traceback" in result.stderr
    assert "ValueError" in result.stderr


def test_invalid_project_setting_option_is_rejected(old_downloader_data_file):
    result = _run_cli(
        "--tailwindplus-data", old_downloader_data_file, "--framework", "svelte"
    )

    assert result.returncode == 2
    assert "invalid choice: 'svelte'" in result.stderr


@pytest.mark.parametrize(
    ("env_name", "value"),
    [
        ("MCP_TAILWINDPLUS_FRAMEWORK", "svelte"),
        ("MCP_TAILWINDPLUS_TAILWIND_VERSION", "5"),
        ("MCP_TAILWINDPLUS_MODE", "none"),
    ],
)
def test_invalid_project_setting_environment_is_rejected(
    old_downloader_data_file, env_name, value
):
    """An invalid setting is rejected before the data file is loaded."""
    result = _run_cli(
        "--tailwindplus-data", old_downloader_data_file, env={env_name: value}
    )

    assert result.returncode == 2
    assert f"{env_name} must be one of" in result.stderr
    assert "Error starting server" not in result.stderr


async def _assert_used_once_downloaded(data_file, download_path, *args):
    """Assert that a server started without components has no tools and says
    where it expects them, and has its tools once they are there."""
    transport = StdioTransport(
        command=sys.executable,
        args=["-c", "from mcp_tailwindplus import main; main()", *args],
        env=dict(os.environ),
    )
    async with Client(transport, mode="legacy") as client:
        assert await client.list_tools() == []
        instructions = client.initialize_result.instructions
        assert "npx github:richardkmichael/tailwindplus-downloader" in instructions
        assert str(download_path) in instructions

        download_path.parent.mkdir(parents=True)
        os.replace(data_file, download_path)
        for _ in range(100):
            if await client.list_tools():
                break
            await asyncio.sleep(0.1)

        result = await client.call_tool("list_component_names", {})
        assert result.data == ["Application UI.Elements.Badges.Simple"]


@pytest.mark.parametrize("args", [[], ["--tailwindplus-data="]])
async def test_components_downloaded_while_serving_are_used(args, data_file, tmp_path):
    """Without a data file, the default path is used once it is there."""
    default = (
        tmp_path / "appdata" / "tailwindplus-downloader" / "components.json"
        if sys.platform == "win32"
        else tmp_path / "home/.local/share/tailwindplus-downloader/components.json"
    )
    await _assert_used_once_downloaded(data_file, default, *args)


async def test_missing_data_file_from_the_environment_is_awaited(
    data_file, tmp_path, monkeypatch
):
    path = tmp_path / "shared" / "components.json"
    monkeypatch.setenv("MCP_TAILWINDPLUS_DATA", str(path))
    await _assert_used_once_downloaded(data_file, path)


def test_download_command_saves_where_the_server_looks(tmp_path):
    """The downloader creates only the folder of its default location."""
    assert "--output" not in _missing_data_file_message(_default_data_file())

    elsewhere = tmp_path / "components.json"
    message = _missing_data_file_message(str(elsewhere))
    assert f'--output="{elsewhere}"' in message
    assert "must be created first" not in message

    message = _missing_data_file_message(str(tmp_path / "new" / "components.json"))
    assert f"The folder {tmp_path / 'new'} must be created first" in message


@pytest.mark.parametrize(
    ("variables", "model_downloads"),
    [
        ({}, False),
        ({"TAILWINDPLUS_EMAIL": "a@example.com"}, False),
        ({"TAILWINDPLUS_EMAIL": "a@example.com", "TAILWINDPLUS_PASSWORD": ""}, False),
        ({"TAILWINDPLUS_EMAIL": "a@example.com", "TAILWINDPLUS_PASSWORD": "b"}, True),
    ],
)
def test_model_downloads_only_with_a_login(variables, model_downloads, monkeypatch):
    for name, value in variables.items():
        monkeypatch.setenv(name, value)
    message = _missing_data_file_message("components.json")

    assert ("without asking first" in message) is model_downloads
    assert ("must run it themselves" in message) is not model_downloads
    assert "a@example.com" not in message


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no XDG folders")
def test_default_data_file_is_in_the_xdg_data_folder(monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", "/data")
    assert _default_data_file() == "/data/tailwindplus-downloader/components.json"


def test_missing_data_file_that_was_named_is_an_error(tmp_path):
    result = _run_cli("--tailwindplus-data", str(tmp_path / "missing.json"))

    assert result.returncode == 2
    assert "data file not found" in result.stderr


def test_cache_dir_is_isolated(tmp_path):
    """The CLI's cache directory is the test's own, on every platform."""
    result = _run_cli("--clear-cache")

    assert result.returncode == 0
    assert f"No cache files found in {tmp_path}" in result.stdout


def test_clear_cache_keeps_files_in_use(tmp_path, monkeypatch, capsys):
    """Clearing the cache removes the files it can and reports the others, as
    on Windows a running server's open cache cannot be removed."""
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    in_use = cache_dir / "tailwindplus_components_cache_a.db"
    free = cache_dir / "tailwindplus_components_cache_b.db"
    for path in (in_use, free):
        path.touch()
    monkeypatch.setattr(mcp_tailwindplus, "user_cache_dir", lambda _: str(cache_dir))
    remove = os.remove

    def refuse_in_use(path):
        if path == str(in_use):
            raise PermissionError(13, "The file is in use", path)
        remove(path)

    monkeypatch.setattr(os, "remove", refuse_in_use)
    mcp_tailwindplus._clear_cache()

    assert [path.name for path in cache_dir.iterdir()] == [in_use.name]
    output = capsys.readouterr().out
    assert f"Not removed: {in_use}" in output
    assert "Cleared 1 cache file(s)" in output


class TestProjectSetting:
    """Test resolving a project setting from the command line and environment."""

    ENV_NAME = "MCP_TAILWINDPLUS_FRAMEWORK"

    def _resolve(self, cli_value):
        return _project_setting(
            argparse.ArgumentParser(),
            cli_value,
            self.ENV_NAME,
            Framework,
            FRAMEWORK_CHOICES,
        )

    def test_option(self, monkeypatch):
        monkeypatch.delenv(self.ENV_NAME, raising=False)
        assert self._resolve("react") is Framework.REACT

    def test_environment(self, monkeypatch):
        monkeypatch.setenv(self.ENV_NAME, "vue")
        assert self._resolve(None) is Framework.VUE

    def test_option_takes_precedence_over_environment(self, monkeypatch):
        monkeypatch.setenv(self.ENV_NAME, "vue")
        assert self._resolve("react") is Framework.REACT

    def test_unset(self, monkeypatch):
        monkeypatch.delenv(self.ENV_NAME, raising=False)
        assert self._resolve(None) is None

    def test_empty_environment_is_unset(self, monkeypatch):
        monkeypatch.setenv(self.ENV_NAME, "")
        assert self._resolve(None) is None


@pytest.fixture
def data_file(tmp_path):
    """A small valid data file."""
    path = tmp_path / "data.json"
    snippet = {
        "code": '<div class="flex">Hello</div>',
        "language": "html",
        "mode": "light",
        "name": "html",
        "preview": "<div>Hello</div>",
        "supportsDarkMode": False,
        "version": 4,
    }
    path.write_text(
        json.dumps(
            {
                "version": "x",
                "downloaded_at": "x",
                "component_count": 1,
                "download_duration": "x",
                "downloader_version": "4.0.0",
                "tailwindplus": {
                    "Application UI": {
                        "Elements": {
                            "Badges": {
                                "Simple": {"name": "Simple", "snippets": [snippet]}
                            }
                        }
                    }
                },
            }
        )
    )
    return str(path)


def test_http_rejects_other_hosts_and_origins(data_file):
    """Over HTTP, requests naming a host other than the bind address or an
    allowed host, or a foreign browser origin, are rejected."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "from mcp_tailwindplus import main; main()",
            "--tailwindplus-data",
            data_file,
            "--transport",
            "http",
            "--port",
            str(port),
            "--allowed-host",
            "*.example.net",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def status(host, origin=None):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.putrequest("POST", "/mcp", skip_host=True)
        connection.putheader("Host", host)
        if origin:
            connection.putheader("Origin", origin)
        body = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "1"},
                },
            }
        ).encode()
        connection.putheader("Content-Type", "application/json")
        connection.putheader("Accept", "application/json, text/event-stream")
        connection.putheader("Content-Length", str(len(body)))
        try:
            connection.endheaders(body)
            return connection.getresponse().status
        finally:
            connection.close()

    try:
        for _ in range(100):
            try:
                status(f"127.0.0.1:{port}")
                break
            except OSError:
                time.sleep(0.1)

        assert status(f"127.0.0.1:{port}") == 200
        assert status(f"localhost:{port}") == 200
        assert status("tunnel.example.net") == 200
        assert status("attacker.example") == 421
        assert status(f"localhost:{port}", origin="http://attacker.example") == 403
    finally:
        server.terminate()
        server.wait(timeout=10)
