import asyncio
import base64
import contextlib
import hashlib
import json
import logging
from collections.abc import AsyncIterator
from dataclasses import asdict
from enum import Enum
from importlib.metadata import metadata

from fastmcp import FastMCP, Skill
from fastmcp.apps import UI_EXTENSION_ID, AppConfig, ResourceCSP
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.skills.provider import SkillCatalogProvider
from fastmcp.tools import ToolResult
from mcp.server.session import ServerSession
from mcp.types import (
    CallToolRequestParams,
    CompletionArgument,
    CompletionContext,
    Icon,
    InitializeRequest,
    InitializeResult,
    PromptReference,
    ResourceTemplateReference,
)

from .preview_viewer import get_preview_viewer_html
from .tailwind_plus import Framework, Mode, TailwindPlus, TailwindVersion

__all__ = ["create_server"]

logger = logging.getLogger(__name__)

# The project's own mark, a grid of component tiles; embedded so the server
# needs no network access to show it.
_ICON_SVG = """\
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
<rect width="64" height="64" rx="14" fill="#1e293b"/>
<rect x="12" y="12" width="18" height="18" rx="4" fill="#34d399"/>
<rect x="34" y="12" width="18" height="18" rx="4" fill="#94a3b8"/>
<rect x="12" y="34" width="18" height="18" rx="4" fill="#94a3b8"/>
<rect x="34" y="34" width="18" height="18" rx="4" fill="#94a3b8"/>
</svg>"""

_ICON = Icon(
    src="data:image/svg+xml;base64," + base64.b64encode(_ICON_SVG.encode()).decode(),
    mime_type="image/svg+xml",
    sizes=["any"],
)

# Skills the server provides, each a folder of the package's skills directory.
_SKILLS = ("build-tailwindplus-page", "update-tailwindplus-components")

# Everything the server lists; it has no prompts.
_LISTED_COMPONENTS = {"tool", "resource", "template"}
_DATA_FILE_CHECK_SECONDS = 2

_PREVIEW_TOOL = "get_component_preview_by_full_name"
_PREVIEW_VIEWER_URI = "ui://tailwindplus/preview-viewer"

_INSTRUCTIONS = """\
TailwindPlus component browser - search, list, and retrieve TailwindPlus components by name.

This server provides access to a comprehensive library of TailwindPlus UI components including:
  - Marketing components (hero sections, feature sections, pricing, testimonials, etc.)
  - Application UI components (forms, navigation, data display, overlays, etc.)
  - eCommerce components (product lists, shopping carts, checkout forms, etc.)

Components are available in multiple frameworks (HTML, React, Vue), Tailwind CSS versions
(3, 4), and theme modes (light, dark, system, none).

Searching:

- search_component_names matches words in component names, visible text (labels, placeholders,
  headings), named parts (icons, UI components, HTML elements, labeled sections such as
  'Mobile menu'), and category descriptions. Each result includes the component's text, so you
  can choose a component without retrieving its code.
- Search with the kind of component, or the words it shows or is built from, such as 'footer',
  'avatar' or 'pricing table', and add words only to narrow the results. Results must match
  every word unless no component does, so a description such as 'footer links copyright' can
  miss the components it describes.
- To see every component of a kind, list the branch a result belongs to with
  list_component_names, such as 'Marketing.Page Sections.Footers'.
- Icons are named by their shape, not their meaning: search 'exclamation triangle' for a
  warning icon.
- find_components_in_code finds the components in a file or page, by their classes and elements,
  also after edits. Use it to identify components already in a project, such as before updating
  them.
- search_components_by_code ranks the components one piece of code may have been copied from,
  also when only part was copied. Use it when a component found is uncertain.

Marking copied code:

- When you add a component's code to a project, put a pair of comments around it, with the
  component's full name and the version returned with its code. They record where the code starts
  and ends, and which version it is, which later updates need:
    Start: Application UI.Forms.Input Groups.Input with leading icon | v.2025-07-15-002529
    End: Application UI.Forms.Input Groups.Input with leading icon | v.2025-07-15-002529
- Use the comment syntax of the place each one goes, such as {/* */} inside JSX or <!-- --> in HTML
  and Vue templates. Give a component nested in another its own pair, inside the outer one.

IMPORTANT - Mode Requirements:

- Always specify framework (html/react/vue), tailwind_version (3/4), and mode when retrieving components
- Application UI and Marketing components: use mode 'light', 'dark', or 'system'
- eCommerce components: use mode 'none' only
- Choose framework, version, and mode that match your project requirements"""


def _homepage_url() -> str | None:
    """Return the project's Homepage URL from its package metadata."""
    for project_url in metadata("mcp-tailwindplus").get_all("Project-URL") or []:
        label, _, url = project_url.partition(",")
        if label.strip() == "Homepage":
            return url.strip()
    return None


def _instructions(
    project_framework: Framework | None,
    project_tailwind_version: TailwindVersion | None,
    project_mode: Mode | None,
) -> str:
    """Return the server instructions, naming the project's settings when given."""
    settings = [
        f"{label} '{setting.value}'"
        for label, setting in (
            ("framework", project_framework),
            ("Tailwind CSS version", project_tailwind_version),
            ("mode", project_mode),
        )
        if setting is not None
    ]
    if not settings:
        return _INSTRUCTIONS
    return (
        f"{_INSTRUCTIONS}\n\n"
        f"Project settings: this project uses {', '.join(settings)}. Use them when "
        "retrieving components unless the user asks otherwise; eCommerce components "
        "still use mode 'none'."
    )


class _RenderedPreviews(Middleware):
    """Tell the model that a preview is rendered, in clients that render it.

    MCP Apps gives the model a result's content, and the viewer its structured
    content. The preview's HTML in the content would cost the model many tokens,
    and without being told that the user sees the preview, the model may draw it
    again. Other clients get the HTML in the content too.
    """

    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        result = await call_next(context)
        if (
            context.message.name != _PREVIEW_TOOL
            or result.is_error
            or context.fastmcp_context is None
            or not context.fastmcp_context.client_supports_extension(UI_EXTENSION_ID)
        ):
            return result
        return ToolResult(
            content=(
                "The user now sees this component's rendered, interactive preview, "
                "so do not draw or describe it again. For its code, call "
                "get_component_by_full_name."
            ),
            structured_content=result.structured_content,
            meta=result.meta,
        )


class _DataFileArrival(Middleware):
    """List nothing until the data file exists, then tell clients that the lists
    changed.

    Tools that cannot work would only mislead the model, and a server that
    refused to start would look like a fault to debug.
    """

    def __init__(self, tailwind_plus_instance: TailwindPlus, instructions: str):
        self._tailwind_plus = tailwind_plus_instance
        # The server's instructions once the file exists.
        self._instructions = instructions
        self._arrived = False
        # Clients that connected with a handshake, as those before protocol
        # version 2026-07-28 do. Later ones subscribe to changes instead.
        self._sessions: list[ServerSession] = []

    async def on_initialize(
        self,
        context: MiddlewareContext[InitializeRequest],
        call_next: CallNext[InitializeRequest, InitializeResult | None],
    ) -> InitializeResult | None:
        if not self._arrived and context.fastmcp_context is not None:
            self._sessions.append(context.fastmcp_context.session)
        return await call_next(context)

    @contextlib.asynccontextmanager
    async def lifespan(self, server: FastMCP) -> AsyncIterator[None]:
        """Wait for the data file while the server runs."""
        waiting = asyncio.create_task(self._list_once_it_exists(server))
        try:
            yield
        finally:
            waiting.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await waiting

    async def _list_once_it_exists(self, server: FastMCP) -> None:
        # In a thread, because the file may be on a slow network filesystem.
        while await asyncio.to_thread(self._tailwind_plus.missing_data_file_message):
            await asyncio.sleep(_DATA_FILE_CHECK_SECONDS)
        self._arrived = True
        server.instructions = self._instructions
        server.enable(components=_LISTED_COMPONENTS)
        await server.notify_tools_changed()
        await server.notify_resources_changed()
        for session in self._sessions:
            try:
                await session.send_tool_list_changed()
                await session.send_resource_list_changed()
            except Exception:
                logger.exception("A client was not told that the lists changed")
        self._sessions.clear()


def create_server(
    tailwind_plus_instance: TailwindPlus,
    version: str = "",
    project_framework: Framework | None = None,
    project_tailwind_version: TailwindVersion | None = None,
    project_mode: Mode | None = None,
) -> FastMCP:
    """Factory function to create server with TailwindPlus instance.

    The project's framework, Tailwind version and mode, when given, are named in
    the server instructions and offered first when clients complete resource
    template parameters.

    While the instance's data file is missing, the server lists nothing, and its
    instructions are the instance's message for that.
    """

    instructions = _instructions(
        project_framework, project_tailwind_version, project_mode
    )
    missing_data_file_message = tailwind_plus_instance.missing_data_file_message()
    data_file_arrival = (
        _DataFileArrival(tailwind_plus_instance, instructions)
        if missing_data_file_message
        else None
    )

    server = FastMCP(
        name="tailwindplus",
        version=version,
        website_url=_homepage_url(),
        icons=[_ICON],
        instructions=missing_data_file_message or instructions,
        # Listings change only when a missing data file arrives, so without one
        # clients are not told to keep them. Reads change only when the data file
        # does. The TTL bounds how long a client keeps results from before a
        # change, including after an update of the server.
        cache_ttl=None if data_file_arrival else 300,
        cache_scope=None if data_file_arrival else "public",
        lifespan=data_file_arrival.lifespan if data_file_arrival else None,
    )

    if data_file_arrival:
        server.disable(components=_LISTED_COMPONENTS)
        server.add_middleware(data_file_arrival)

    server.add_middleware(_RenderedPreviews())

    server.tool(
        tailwind_plus_instance.list_component_names,
        description="List TailwindPlus component names, sorted, optionally only those under a branch such as 'Application UI.Forms'. The full list is long, so prefer a branch or search_component_names",
        tags={"list", "components", "browse"},
        annotations={
            "title": "List Components",
            "readOnlyHint": True,
            "idempotentHint": True,
        },
    )

    server.tool(
        tailwind_plus_instance.get_component_by_full_name,
        description="Retrieve component code (HTML/React/Vue) for a specific TailwindPlus component by full name, framework, version, and mode",
        tags={"get", "components", "retrieve"},
        annotations={
            "title": "Get Component by Full Name",
            "readOnlyHint": True,
            "idempotentHint": True,
        },
    )

    # Clients cache the viewer page by its address, so a changed page gets
    # another one; an old page cannot read the results of a new version.
    page_hash = hashlib.sha256(get_preview_viewer_html().encode()).hexdigest()[:12]
    preview_viewer_uri = f"{_PREVIEW_VIEWER_URI}/{page_hash}"

    server.tool(
        tailwind_plus_instance.get_component_preview_by_full_name,
        description="Preview a specific TailwindPlus component by full name, framework, version, and mode. Clients that support MCP Apps show the user the rendered preview; others receive its HTML",
        tags={"get", "components", "preview"},
        annotations={
            "title": "Get Component Preview by Full Name",
            "readOnlyHint": True,
            "idempotentHint": True,
        },
        app=AppConfig(resource_uri=preview_viewer_uri),
    )

    # The address without the hash is the one earlier versions gave, which a
    # client's cached tool list may still have.
    for uri in (preview_viewer_uri, _PREVIEW_VIEWER_URI):
        server.resource(
            uri,
            name="TailwindPlus Preview Viewer",
            description="MCP Apps viewer for rendering TailwindPlus component previews",
            tags={"app", "preview", "viewer"},
            app=AppConfig(
                csp=ResourceCSP(
                    resource_domains=[
                        "https://rsms.me",
                        "https://cdn.jsdelivr.net",
                        "https://tailwindcss.com",
                        "https://unpkg.com",
                        "https://images.unsplash.com",
                    ],
                ),
            ),
        )(get_preview_viewer_html)

    server.tool(
        tailwind_plus_instance.search_component_names,
        description="Search TailwindPlus components by name, visible text (labels, placeholders, headings), named parts (icons, UI components, HTML elements such as nav or table, and labeled sections such as 'Mobile menu'), and category description. Returns the best matches first, each with its visible text and parts, so you can choose without retrieving the code",
        tags={"search", "components", "find"},
        annotations={
            "title": "Search Components",
            "readOnlyHint": True,
            "idempotentHint": True,
        },
    )

    server.tool(
        tailwind_plus_instance.search_components_by_code,
        description="Find the TailwindPlus components that code was most likely copied from, such as a component copied into a project and edited since, or part of one. Compares classes and elements regardless of order, and returns each component's closest Tailwind version and mode with a similarity from 0 to 1",
        tags={"search", "components", "code"},
        annotations={
            "title": "Search Components by Code",
            "readOnlyHint": True,
            "idempotentHint": True,
        },
    )

    server.tool(
        tailwind_plus_instance.find_components_in_code,
        description="Find all the TailwindPlus components in code that may hold several, such as a whole file or page, also after edits. Returns each component once, clearest first, with its closest Tailwind version and mode and the share of it found, from 0 to 1. To compare alternatives for one component, use search_components_by_code",
        tags={"search", "components", "code"},
        annotations={
            "title": "Find Components in Code",
            "readOnlyHint": True,
            "idempotentHint": True,
        },
    )

    server.tool(
        tailwind_plus_instance.list_tailwindplus_information,
        description="Get TailwindPlus metadata information including version, download date, component count, etc. Also reports a changed data file that could not be used",
        tags={"info", "metadata", "version"},
        annotations={
            "title": "List TailwindPlus Information",
            "readOnlyHint": True,
            "idempotentHint": True,
        },
    )

    # Each level of a component's dotted name is its own URI path segment, so
    # clients can complete the name one level at a time.
    component_code_uri = (
        "twplus://components/{product}/{category}/{subcategory}/{component}"
        "/{framework}/{tailwind_version}/{mode}"
    )
    component_preview_uri = f"{component_code_uri}/preview"

    def warn_about_unaddressable_names() -> None:
        unaddressable_names = [
            name
            for name in tailwind_plus_instance.list_component_names()
            if name.count(".") != 3 or "/" in name
        ]
        if unaddressable_names:
            logger.warning(
                "%d component names are not product.category.subcategory.component "
                "without '/', so twplus:// resources cannot address them; tools "
                "still can: %s",
                len(unaddressable_names),
                ", ".join(unaddressable_names),
            )

    # The cache may still be building, and serving need not wait for it.
    tailwind_plus_instance.call_when_open(warn_about_unaddressable_names)

    def read_component_code(
        product: str,
        category: str,
        subcategory: str,
        component: str,
        framework: str,
        tailwind_version: str,
        mode: str,
    ) -> str:
        """Return a component's code and metadata as JSON."""
        found = tailwind_plus_instance.get_component_by_full_name(
            ".".join((product, category, subcategory, component)),
            Framework(framework),
            TailwindVersion(tailwind_version),
            Mode(mode),
        )
        return json.dumps(asdict(found), default=lambda enum: enum.value)

    def read_component_preview(
        product: str,
        category: str,
        subcategory: str,
        component: str,
        framework: str,
        tailwind_version: str,
        mode: str,
    ) -> str:
        """Return a component's preview HTML."""
        return tailwind_plus_instance.get_component_preview_by_full_name(
            ".".join((product, category, subcategory, component)),
            Framework(framework),
            TailwindVersion(tailwind_version),
            Mode(mode),
        )

    server.resource(
        component_code_uri,
        name="TailwindPlus Component Code",
        description="Get component code as JSON",
        mime_type="application/json",
        tags={"resource", "component", "code"},
    )(read_component_code)

    server.resource(
        component_preview_uri,
        name="TailwindPlus Component Preview",
        description="Get component preview HTML",
        mime_type="text/html",
        tags={"resource", "component", "preview"},
    )(read_component_preview)

    name_levels = ("product", "category", "subcategory", "component")

    def complete_component_argument(
        ref: PromptReference | ResourceTemplateReference,
        argument: CompletionArgument,
        context: CompletionContext | None,
    ) -> list[str] | None:
        """Complete the parameters of the component resource templates."""
        if not isinstance(ref, ResourceTemplateReference) or ref.uri not in (
            component_code_uri,
            component_preview_uri,
        ):
            return None

        chosen = (context.arguments or {}) if context else {}

        if argument.name in name_levels:
            # Each level's choices depend on the levels chosen before it.
            parent_names = name_levels[: name_levels.index(argument.name)]
            parent_levels = [chosen.get(name) for name in parent_names]
            if None in parent_levels:
                return None
            choices = tailwind_plus_instance.component_name_levels(parent_levels)
        elif argument.name == "mode":
            product = chosen.get("product")
            modes = (
                tailwind_plus_instance.modes_for_product(product)
                if product
                else list(Mode)
            )
            choices = _project_value_first([mode.value for mode in modes], project_mode)
        elif argument.name == "framework":
            choices = _project_value_first(
                [framework.value for framework in Framework], project_framework
            )
        elif argument.name == "tailwind_version":
            # Clients may preselect the first suggestion, so without a project
            # setting, offer the current version first.
            choices = _project_value_first(
                sorted((version.value for version in TailwindVersion), reverse=True),
                project_tailwind_version,
            )
        else:
            return None

        return _matching_choices(choices, argument.value)

    server.add_completion_handler(complete_component_argument)

    server.add_provider(
        SkillCatalogProvider(
            [
                Skill.from_package("mcp_tailwindplus", f"skills/{name}")
                for name in _SKILLS
            ]
        )
    )

    return server


def _project_value_first(choices: list[str], project_value: Enum | None) -> list[str]:
    """Move the project's setting to the front of the choices, so a client that
    preselects the first suggestion fills it in."""
    if project_value is None or project_value.value not in choices:
        return choices
    return [project_value.value] + [
        choice for choice in choices if choice != project_value.value
    ]


def _matching_choices(choices: list[str], typed: str) -> list[str]:
    """Return the choices matching typed text, case-insensitively: those that
    start with it first, then those that contain it elsewhere."""
    needle = typed.lower()
    starting = [choice for choice in choices if choice.lower().startswith(needle)]
    containing = [
        choice
        for choice in choices
        if needle in choice.lower() and not choice.lower().startswith(needle)
    ]
    return starting + containing
