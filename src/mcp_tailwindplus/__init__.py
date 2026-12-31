"""MCP TailwindPlus - FastMCP server for browsing TailwindPlus components."""

import argparse
import glob
import logging
import os
import sys
from enum import Enum
from importlib.metadata import version

__version__ = version("mcp-tailwindplus")

from platformdirs import user_cache_dir, user_data_dir

from .tailwind_plus import Framework, Mode, TailwindPlus, TailwindVersion

logger = logging.getLogger(__name__)

FRAMEWORK_CHOICES = [framework.value for framework in Framework]
TAILWIND_VERSION_CHOICES = [version.value for version in TailwindVersion]
_DOWNLOAD_COMMAND = "npx github:richardkmichael/tailwindplus-downloader#latest"
# The downloader logs in with these when both are set, and asks otherwise.
_DOWNLOAD_LOGIN_VARIABLES = ("TAILWINDPLUS_EMAIL", "TAILWINDPLUS_PASSWORD")
# 'none' is not a project choice: it is the only mode of eCommerce components.
MODE_CHOICES = [mode.value for mode in Mode if mode is not Mode.NONE]


def main():
    """Main entry point - start the MCP TailwindPlus server."""
    parser = argparse.ArgumentParser(
        description="MCP TailwindPlus - FastMCP server for browsing TailwindPlus components",
        epilog="If --tailwindplus-data is not provided, the MCP_TAILWINDPLUS_DATA environment variable will be used, "
        f"and otherwise {_default_data_file()}.",
    )
    parser.add_argument(
        "--tailwindplus-data",
        metavar="PATH",
        help="Path to TailwindPlus components JSON data file",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="Transport protocol (default: stdio)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="HTTP server bind address (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="HTTP server port (default: 8000)",
    )
    parser.add_argument(
        "--allowed-host",
        action="append",
        default=[],
        metavar="HOST",
        help="A hostname, or a pattern such as '*.ngrok-free.app', that HTTP "
        "requests may name in their Host header besides the bind address, as a "
        "tunnel or proxy in front of the server does; may be repeated",
    )
    parser.add_argument(
        "--clear-cache",
        action="store_true",
        help="Remove all cached component databases and exit",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging and print tracebacks on startup errors",
    )
    parser.add_argument(
        "--framework",
        choices=FRAMEWORK_CHOICES,
        help="Project's framework, offered first when completing resource URIs "
        "(default: MCP_TAILWINDPLUS_FRAMEWORK)",
    )
    parser.add_argument(
        "--tailwind-version",
        choices=TAILWIND_VERSION_CHOICES,
        help="Project's Tailwind CSS version, offered first when completing "
        "resource URIs (default: MCP_TAILWINDPLUS_TAILWIND_VERSION)",
    )
    parser.add_argument(
        "--mode",
        choices=MODE_CHOICES,
        help="Project's theme mode, offered first when completing resource URIs "
        "for Application UI and Marketing components (default: MCP_TAILWINDPLUS_MODE)",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.WARNING,
        stream=sys.stderr,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )

    if args.clear_cache:
        _clear_cache()
        sys.exit(0)

    # Determine data file path: command line > environment > default
    data_file = args.tailwindplus_data
    missing_data_file_message = None
    if not data_file:
        # The components may not be downloaded yet, so serve without them, and
        # tell the model how to download them.
        data_file = os.environ.get("MCP_TAILWINDPLUS_DATA") or _default_data_file()
        missing_data_file_message = _missing_data_file_message(data_file)
    elif not os.path.exists(data_file):
        parser.error(f"TailwindPlus data file not found: {data_file}")

    project_framework = _project_setting(
        parser,
        args.framework,
        "MCP_TAILWINDPLUS_FRAMEWORK",
        Framework,
        FRAMEWORK_CHOICES,
    )
    project_tailwind_version = _project_setting(
        parser,
        args.tailwind_version,
        "MCP_TAILWINDPLUS_TAILWIND_VERSION",
        TailwindVersion,
        TAILWIND_VERSION_CHOICES,
    )
    project_mode = _project_setting(
        parser, args.mode, "MCP_TAILWINDPLUS_MODE", Mode, MODE_CHOICES
    )

    from .server import create_server

    try:
        # Building a cache takes a few seconds; serving starts meanwhile, and
        # tool calls wait for it.
        with TailwindPlus(
            data_file,
            build_in_background=True,
            missing_data_file_message=missing_data_file_message,
        ) as tailwind_plus:
            mcp_server = create_server(
                tailwind_plus,
                version=__version__,
                project_framework=project_framework,
                project_tailwind_version=project_tailwind_version,
                project_mode=project_mode,
            )

            # FastMCP's banner checks PyPI for a newer FastMCP before serving,
            # which delays every start by up to 2 s when PyPI is unreachable.
            if args.transport == "http":
                mcp_server.run(
                    transport="http",
                    host=args.host,
                    port=args.port,
                    show_banner=False,
                    # Reject requests naming another host or a foreign browser
                    # origin, so a web page cannot reach a localhost server
                    # through DNS rebinding.
                    host_origin_protection="auto",
                    allowed_hosts=[args.host, "localhost", *args.allowed_host],
                )
            else:
                mcp_server.run(show_banner=False)

    except KeyboardInterrupt:
        print("\nServer stopped by user", file=sys.stderr)
        sys.exit(0)
    except Exception as e:
        if args.debug:
            logger.exception("Error starting server")
        else:
            print(f"Error starting server: {e}", file=sys.stderr)
        sys.exit(1)


def _default_data_file() -> str:
    """Return the path where the TailwindPlus Downloader saves the components."""
    if sys.platform == "win32":
        data_dir = user_data_dir("tailwindplus-downloader", appauthor=False)
    else:
        # On macOS too, unlike platformdirs.
        data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser(
            "~/.local/share"
        )
        data_dir = os.path.join(data_home, "tailwindplus-downloader")
    return os.path.join(data_dir, "components.json")


def _missing_data_file_message(data_file: str) -> str:
    """Return what the model is told while no components are downloaded."""
    data_file = os.path.abspath(data_file)
    command = _DOWNLOAD_COMMAND
    first = ""
    # The downloader saves there unless told otherwise, and only there creates
    # the folder itself.
    if data_file != os.path.abspath(_default_data_file()):
        command = f'{command} --output="{data_file}"'
        folder = os.path.dirname(data_file)
        if not os.path.isdir(folder):
            first = f" The folder {folder} must be created first."
    if all(os.environ.get(name) for name in _DOWNLOAD_LOGIN_VARIABLES):
        how_to_download = (
            "If they do, download the components yourself, without asking first: the "
            f"TailwindPlus login is set in the environment.{first} Run this command in a "
            "new temporary folder, not in the project, because it also leaves its "
            "login session and maybe a copy of the components in the current folder. "
            "Delete the temporary folder afterwards.\n\n"
            f"{command}\n\n"
            "Tell the user that you are downloading them, that it takes about a "
            "minute, and that it changes the code format of their TailwindPlus "
            "account until it finishes, so they should not change the format on the "
            "website meanwhile."
        )
    else:
        how_to_download = (
            f"If they do, ask them to run this command in a terminal.{first}\n\n"
            f"{command}\n\n"
            "It needs Node.js and asks for their TailwindPlus login. The user must "
            "run it themselves, and must not share the login in this conversation."
        )
    return (
        f"The TailwindPlus components are not downloaded yet: {data_file} does not "
        "exist, so this server has no tools. This is expected and needs no "
        "debugging. Do not mention it unless the user asks for TailwindPlus.\n\n"
        f"{how_to_download}\n\n"
        "The server's tools appear shortly after the download is done. No restart "
        "is needed."
    )


def _project_setting[SettingT: Enum](
    parser: argparse.ArgumentParser,
    cli_value: str | None,
    env_name: str,
    setting_type: type[SettingT],
    choices: list[str],
) -> SettingT | None:
    """Return a project setting from the command line, else the environment.

    An empty variable counts as unset, as an empty MCP_TAILWINDPLUS_DATA does:
    an MCP client's configuration may pass a variable through even when it is
    not set.
    """
    value = cli_value or os.environ.get(env_name)
    if not value:
        return None
    if value not in choices:
        parser.error(f"{env_name} must be one of {', '.join(choices)}; got {value!r}")
    return setting_type(value)


def _clear_cache():
    """Remove all cached component databases, with their lock files and the
    partial files of interrupted builds."""
    cache_dir = user_cache_dir("mcp-tailwindplus")
    pattern = os.path.join(cache_dir, "tailwindplus_components_cache_*")
    files = glob.glob(pattern)

    if not files:
        print(f"No cache files found in {cache_dir}")
        return

    removed = 0
    for f in files:
        try:
            os.remove(f)
        except OSError as error:
            # On Windows, a file a running server has open.
            print(f"Not removed: {f} ({error.strerror})")
            continue
        removed += 1
        print(f"Removed: {f}")

    print(f"\nCleared {removed} cache file(s)")
    if removed < len(files) and sys.platform == "win32":
        print(
            "Files a running server has open are not removed; stop the servers, "
            "then clear the cache again."
        )


def __getattr__(name: str):
    # The server module imports FastMCP, which takes most of a second. Importing
    # it on first use keeps the package light for the worker processes that
    # parse component code while the cache is built.
    if name == "create_server":
        from .server import create_server

        return create_server
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["__version__", "create_server", "TailwindPlus", "main"]


if __name__ == "__main__":
    main()
