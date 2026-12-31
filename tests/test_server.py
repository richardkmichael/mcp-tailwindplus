import asyncio
import json
import os
import re

import pytest
from fastmcp import Client
from fastmcp.apps import UI_EXTENSION_ID
from fastmcp.client.messages import MessageHandler
from fastmcp.exceptions import ResourceError, ToolError
from fastmcp.skills import SkillsClientExtension
from mcp.client import advertise
from mcp.types import ResourceTemplateReference

import mcp_tailwindplus.server as server_module
from mcp_tailwindplus.server import create_server
from mcp_tailwindplus.tailwind_plus import (
    Framework,
    Mode,
    TailwindPlus,
    TailwindVersion,
)


@pytest.fixture
def sample_mcp_data():
    """Sample TailwindPlus data for MCP testing with new format."""
    return {
        "version": "test-server-2025-07-15",
        "downloaded_at": "2025-07-15T00:00:00.000Z",
        "component_count": 4,
        "download_duration": "1.0s",
        "downloader_version": "3.0.0",
        "tailwindplus": {
            "Application UI": {
                "Forms": {
                    "Input Groups": {
                        "With icon": {
                            "name": "With icon",
                            "snippets": [
                                {
                                    "code": '<input class="form-input" type="text">',
                                    "language": "html",
                                    "mode": "light",
                                    "name": "html",
                                    "preview": "<div>Input with icon preview</div>",
                                    "supportsDarkMode": False,
                                    "version": 4,
                                }
                            ],
                        }
                    },
                    "Select Menus": {
                        "Basic": {
                            "name": "Basic",
                            "snippets": [
                                {
                                    "code": '<select class="form-select"></select>',
                                    "language": "html",
                                    "mode": "light",
                                    "name": "html",
                                    "preview": "<div>Basic select preview</div>",
                                    "supportsDarkMode": True,
                                    "version": 4,
                                }
                            ],
                        }
                    },
                },
                "Navigation": {
                    "Breadcrumbs": {
                        "Simple": {
                            "name": "Simple",
                            "snippets": [
                                {
                                    "code": '<nav aria-label="Breadcrumb"></nav>',
                                    "language": "html",
                                    "mode": "light",
                                    "name": "html",
                                    "preview": "<nav>Simple breadcrumb preview</nav>",
                                    "supportsDarkMode": True,
                                    "version": 4,
                                },
                                {
                                    "code": '<nav aria-label="Breadcrumb" class="dark"></nav>',
                                    "language": "html",
                                    "mode": "dark",
                                    "name": "html",
                                    "preview": "<nav>Simple breadcrumb preview</nav>",
                                    "supportsDarkMode": True,
                                    "version": 4,
                                },
                                {
                                    "code": '<nav aria-label="Breadcrumb" class="system"></nav>',
                                    "language": "html",
                                    "mode": "system",
                                    "name": "html",
                                    "preview": "<nav>Simple breadcrumb preview</nav>",
                                    "supportsDarkMode": True,
                                    "version": 4,
                                },
                            ],
                        }
                    }
                },
            },
            "Marketing": {
                "Hero Sections": {
                    "Centered": {
                        "name": "Centered",
                        "snippets": [
                            {
                                "code": '<section class="hero"></section>',
                                "language": "html",
                                "mode": "light",
                                "name": "html",
                                "preview": "<section>Centered hero preview</section>",
                                "supportsDarkMode": False,
                                "version": 4,
                            }
                        ],
                    }
                }
            },
        },
    }


@pytest.fixture
def data_file(sample_mcp_data, tmp_path):
    """Write sample MCP data to a temp file and return its path."""
    path = tmp_path / "test-server-data.json"
    path.write_text(json.dumps(sample_mcp_data))
    return str(path)


@pytest.fixture
def mcp_server(data_file, tmp_path):
    """Create server with test data from temp file."""
    test_tailwind_plus = TailwindPlus(data_file, cache_dir=str(tmp_path))
    yield create_server(test_tailwind_plus, version="0.0.0-test")
    test_tailwind_plus.close()


class TestMCPServerFunctionality:
    """Test FastMCP server functionality using proper FastMCP testing patterns."""

    @pytest.mark.asyncio
    async def test_list_component_names_by_prefix(self, mcp_server):
        async with Client(mcp_server) as client:
            result = await client.call_tool(
                "list_component_names", {"prefix": "Application UI.Forms"}
            )
        assert result.structured_content == {
            "result": [
                "Application UI.Forms.Input Groups.With icon",
                "Application UI.Forms.Select Menus.Basic",
            ]
        }

    @pytest.mark.asyncio
    async def test_list_all_component_names(self, mcp_server):
        """Test the list_component_names tool."""
        async with Client(mcp_server) as client:
            result = await client.call_tool("list_component_names", {})

            assert len(result.content) == 1
            assert result.content[0].text is not None

            # The result comes back as JSON string from FastMCP Client
            component_names = json.loads(result.content[0].text)
            assert isinstance(component_names, list)
            assert len(component_names) == 4

            expected_names = [
                "Application UI.Forms.Input Groups.With icon",
                "Application UI.Forms.Select Menus.Basic",
                "Application UI.Navigation.Breadcrumbs.Simple",
                "Marketing.Hero Sections.Centered",
            ]
            assert sorted(component_names) == sorted(expected_names)

    @pytest.mark.asyncio
    async def test_get_component_by_full_name_exists(self, mcp_server):
        """Test getting an existing component."""
        async with Client(mcp_server) as client:
            result = await client.call_tool(
                "get_component_by_full_name",
                {
                    "full_name": "Application UI.Forms.Input Groups.With icon",
                    "framework": "html",
                    "tailwind_version": "4",
                    "mode": "light",
                },
            )

            assert len(result.content) == 1
            assert result.content[0].text is not None

            # Parse the JSON result
            component_data = json.loads(result.content[0].text)
            assert isinstance(component_data, dict)
            assert (
                component_data["full_name"]
                == "Application UI.Forms.Input Groups.With icon"
            )
            assert component_data["name"] == "With icon"
            assert component_data["version"] == "test-server-2025-07-15"
            assert component_data["framework"] == "html"
            assert component_data["language"] == "html"
            assert component_data["tailwind_version"] == "4"
            assert isinstance(component_data["code"], str)
            assert "form-input" in component_data["code"]

    @pytest.mark.asyncio
    async def test_get_component_by_full_name_not_exists(self, mcp_server):
        """Test getting a non-existent component."""
        async with Client(mcp_server) as client:
            # Should raise ToolError for non-existent component (converted from ComponentNotFoundError)
            with pytest.raises(ToolError) as exc_info:
                await client.call_tool(
                    "get_component_by_full_name",
                    {
                        "full_name": "nonexistent.component",
                        "framework": "html",
                        "tailwind_version": "4",
                        "mode": "light",
                    },
                )

            # Verify the error message contains helpful information
            error_message = str(exc_info.value)
            assert "nonexistent.component" in error_message
            assert "not found" in error_message.lower()

    @pytest.mark.asyncio
    async def test_get_component_by_full_name_with_suggestions(self, mcp_server):
        """Test that error includes suggestions for similar component names."""
        async with Client(mcp_server) as client:
            # Try a name that should generate suggestions
            with pytest.raises(ToolError) as exc_info:
                await client.call_tool(
                    "get_component_by_full_name",
                    {
                        "full_name": "Application.Forms.Wrong",
                        "framework": "html",
                        "tailwind_version": "4",
                        "mode": "light",
                    },
                )

            # Verify suggestions are included in the ToolError message
            error_message = str(exc_info.value)
            assert "Application.Forms.Wrong" in error_message
            assert "not found" in error_message.lower()
            # Should contain suggestions since "application" and "forms" are valid parts
            assert (
                "did you mean" in error_message.lower() or len(error_message) > 50
            )  # Has suggestions

    @pytest.mark.asyncio
    async def test_search_component_names(self, mcp_server):
        """Results carry each component's name, prose, parts and matched
        description."""
        async with Client(mcp_server) as client:
            result = await client.call_tool(
                "search_component_names", {"search_term": "Forms"}
            )

        results = json.loads(result.content[0].text)
        assert sorted(r["full_name"] for r in results) == [
            "Application UI.Forms.Input Groups.With icon",
            "Application UI.Forms.Select Menus.Basic",
        ]
        assert set(results[0]) == {"full_name", "prose", "parts", "description"}

    @pytest.mark.asyncio
    async def test_search_components_case_insensitive(self, mcp_server):
        """Test case insensitive search."""
        async with Client(mcp_server) as client:
            result_lower = await client.call_tool(
                "search_component_names", {"search_term": "hero"}
            )
            result_upper = await client.call_tool(
                "search_component_names", {"search_term": "HERO"}
            )

        lower_results = json.loads(result_lower.content[0].text)
        assert lower_results == json.loads(result_upper.content[0].text)
        assert [r["full_name"] for r in lower_results] == [
            "Marketing.Hero Sections.Centered"
        ]

    @pytest.mark.asyncio
    async def test_search_limit(self, mcp_server):
        async with Client(mcp_server) as client:
            result = await client.call_tool(
                "search_component_names",
                {"search_term": "Application UI", "limit": 1},
            )
        assert len(json.loads(result.content[0].text)) == 1

    @pytest.mark.asyncio
    async def test_search_components_by_code(self, mcp_server):
        """Results carry each component's name, closest variant and similarity."""
        async with Client(mcp_server) as client:
            result = await client.call_tool(
                "search_components_by_code",
                {"code": '<select class="form-select"></select>', "framework": "html"},
            )

        [match, *_] = json.loads(result.content[0].text)
        assert match == {
            "full_name": "Application UI.Forms.Select Menus.Basic",
            "tailwind_version": "4",
            "mode": "light",
            "similarity": 1.0,
        }

    @pytest.mark.asyncio
    async def test_find_components_in_code(self, mcp_server):
        """Results carry each component's name, closest variant and coverage."""
        async with Client(mcp_server) as client:
            result = await client.call_tool(
                "find_components_in_code",
                {"code": '<select class="form-select"></select>', "framework": "html"},
            )

        assert result.structured_content == {
            "result": [
                {
                    "full_name": "Application UI.Forms.Select Menus.Basic",
                    "tailwind_version": "4",
                    "mode": "light",
                    "coverage": 1.0,
                }
            ]
        }

    @pytest.mark.asyncio
    async def test_search_components_no_matches(self, mcp_server):
        """Test search with no matches."""
        async with Client(mcp_server) as client:
            result = await client.call_tool(
                "search_component_names", {"search_term": "nonexistent"}
            )
        assert result.structured_content == {"result": []}


class TestMCPServerMetadata:
    """Test FastMCP server metadata and configuration."""

    def test_server_name_and_instructions(self, mcp_server):
        """Test server name and instructions."""
        assert mcp_server.name == "tailwindplus"
        assert "component browser" in mcp_server.instructions.lower()

    @pytest.mark.asyncio
    async def test_server_identity(self, mcp_server):
        """Clients receive the project's website and icon."""
        async with Client(mcp_server) as client:
            server_info = client.server_info

        assert (
            server_info.website_url
            == "https://github.com/richardkmichael/mcp-tailwindplus"
        )
        [icon] = server_info.icons
        assert icon.mime_type == "image/svg+xml"
        assert icon.src.startswith("data:image/svg+xml;base64,")

    def test_instructions_describe_searching(self, mcp_server):
        assert "search_component_names matches words" in mcp_server.instructions
        assert "Start: Application UI." in mcp_server.instructions
        assert "End: Application UI." in mcp_server.instructions
        assert "Results must match" in mcp_server.instructions
        assert "list the branch a result belongs to" in mcp_server.instructions
        assert "exclamation triangle" in mcp_server.instructions

    def test_instructions_name_project_settings(self, data_file, tmp_path):
        with TailwindPlus(data_file, cache_dir=str(tmp_path)) as tailwind_plus:
            server = create_server(
                tailwind_plus,
                project_framework=Framework.REACT,
                project_tailwind_version=TailwindVersion.V4,
                project_mode=Mode.SYSTEM,
            )
        assert (
            "this project uses framework 'react', Tailwind CSS version '4', "
            "mode 'system'"
        ) in server.instructions

    def test_instructions_without_project_settings(self, mcp_server):
        assert "Project settings" not in mcp_server.instructions

    @pytest.mark.asyncio
    async def test_server_tools_exist(self, mcp_server):
        """Test that all expected tools are registered."""
        tools = await mcp_server.list_tools()
        tool_names = [t.name for t in tools]

        expected_tools = [
            "list_component_names",
            "get_component_by_full_name",
            "get_component_preview_by_full_name",
            "search_component_names",
            "search_components_by_code",
            "find_components_in_code",
        ]

        for tool_name in expected_tools:
            assert tool_name in tool_names

    @pytest.mark.asyncio
    async def test_tool_metadata(self, mcp_server):
        """Test tool metadata and annotations."""
        tools = await mcp_server.list_tools()
        tools_by_name = {t.name: t for t in tools}

        # Test list tool
        list_tool = tools_by_name["list_component_names"]
        assert list_tool.description.startswith("List TailwindPlus component names")
        assert "list" in list_tool.tags
        assert "components" in list_tool.tags
        assert list_tool.annotations.read_only_hint is True
        assert list_tool.annotations.idempotent_hint is True

        # Test get tool
        get_tool = tools_by_name["get_component_by_full_name"]
        assert (
            get_tool.description
            == "Retrieve component code (HTML/React/Vue) for a specific TailwindPlus component by full name, framework, version, and mode"
        )
        assert "get" in get_tool.tags
        assert "components" in get_tool.tags

        # Test search tool
        search_tool = tools_by_name["search_component_names"]
        assert search_tool.description.startswith(
            "Search TailwindPlus components by name, visible text"
        )
        assert "search" in search_tool.tags
        assert "components" in search_tool.tags

    @pytest.mark.asyncio
    async def test_cache_hints(self, mcp_server):
        """Test that listings and reads carry public five-minute cache hints."""
        async with Client(mcp_server) as client:
            tools = await client.list_tools_mcp()
            viewer = await client.read_resource_mcp("ui://tailwindplus/preview-viewer")

        for result in (tools, viewer):
            assert result.ttl_ms == 300_000
            assert result.cache_scope == "public"


class TestMCPAppsPreviewViewer:
    """Test MCP Apps preview viewer configuration."""

    @pytest.mark.asyncio
    async def test_preview_viewer_resource_exists(self, mcp_server):
        """Test that the ui:// preview viewer resource is registered."""
        resources = await mcp_server.list_resources()
        resource_uris = [str(r.uri) for r in resources]
        assert "ui://tailwindplus/preview-viewer" in resource_uris

    @pytest.mark.asyncio
    async def test_preview_viewer_mime_type(self, mcp_server):
        """Test that the preview viewer uses the MCP Apps MIME type, not plain text/html."""
        resources = await mcp_server.list_resources()
        viewer = next(
            r for r in resources if str(r.uri) == "ui://tailwindplus/preview-viewer"
        )
        assert viewer.mime_type == "text/html;profile=mcp-app"

    @pytest.mark.asyncio
    async def test_preview_viewer_html_content(self, mcp_server):
        """Test that the preview viewer returns valid HTML with the ext-apps SDK."""
        result = await mcp_server.read_resource("ui://tailwindplus/preview-viewer")
        html = result.contents[0].content
        assert "ontoolresult" in html
        assert "ext-apps" in html
        assert "preview-container" in html
        assert "tw-component-css" in html

    @pytest.mark.asyncio
    async def test_preview_viewer_has_no_hashed_assets(self, mcp_server):
        """The viewer loads no TailwindPlus build assets, whose hashed URLs stop
        resolving when TailwindPlus rebuilds its site."""
        result = await mcp_server.read_resource("ui://tailwindplus/preview-viewer")
        assert "plus-assets" not in result.contents[0].content

    @pytest.mark.asyncio
    async def test_preview_tool_has_app_config(self, mcp_server):
        """Test that the preview tool declares an app resource URI."""
        tools = await mcp_server.list_tools()
        preview_tool = next(
            t for t in tools if t.name == "get_component_preview_by_full_name"
        )
        tool_meta = preview_tool.meta or {}
        ui_meta = tool_meta.get("ui", tool_meta.get("fastmcp", {}).get("ui", {}))
        uri = ui_meta.get("resourceUri")
        assert uri.startswith("ui://tailwindplus/preview-viewer/")

        page = await mcp_server.read_resource(uri)
        unversioned = await mcp_server.read_resource("ui://tailwindplus/preview-viewer")
        assert page.contents[0].content == unversioned.contents[0].content

    @pytest.mark.asyncio
    async def test_changed_viewer_page_has_another_address(
        self, data_file, tmp_path, monkeypatch
    ):
        """Clients cache the page by its address, so a changed page needs
        another one to be read."""

        async def viewer_uri():
            with TailwindPlus(data_file, cache_dir=str(tmp_path)) as tailwind_plus:
                tools = await create_server(tailwind_plus).list_tools()
            [uri] = {
                t.meta["ui"]["resourceUri"] for t in tools if "ui" in (t.meta or {})
            }
            return uri

        first = await viewer_uri()
        assert await viewer_uri() == first
        monkeypatch.setattr(
            "mcp_tailwindplus.server.get_preview_viewer_html", lambda: "changed"
        )
        assert await viewer_uri() != first

    PREVIEW_CALL = (
        "get_component_preview_by_full_name",
        {
            "full_name": "Application UI.Forms.Input Groups.With icon",
            "framework": "html",
            "tailwind_version": "4",
            "mode": "light",
        },
    )

    @pytest.mark.asyncio
    async def test_model_is_told_a_preview_is_rendered(self, mcp_server):
        """In a client that renders MCP Apps, the model reads a note, and the
        viewer gets the HTML."""
        extensions = [advertise(UI_EXTENSION_ID)]
        async with Client(mcp_server, extensions=extensions) as client:
            result = await client.call_tool(*self.PREVIEW_CALL)

        [content] = result.content
        assert "now sees" in content.text
        assert "<div>" not in content.text
        assert result.structured_content == {
            "result": "<div>Input with icon preview</div>"
        }

    @pytest.mark.asyncio
    async def test_other_clients_get_the_preview_html(self, mcp_server):
        async with Client(mcp_server) as client:
            result = await client.call_tool(*self.PREVIEW_CALL)

        assert result.content[0].text == "<div>Input with icon preview</div>"

    @pytest.mark.asyncio
    async def test_preview_errors_are_not_reported_as_rendered(self, mcp_server):
        name, arguments = self.PREVIEW_CALL
        extensions = [advertise(UI_EXTENSION_ID)]
        async with Client(mcp_server, extensions=extensions) as client:
            with pytest.raises(ToolError, match="not found"):
                await client.call_tool(name, {**arguments, "full_name": "No.Such.One"})

    @pytest.mark.asyncio
    async def test_twplus_preview_resource_uses_text_html(self, mcp_server):
        """Test that the twplus:// preview resource uses text/html, not the MCP Apps MIME type."""
        templates = await mcp_server.list_resource_templates()
        preview_template = next(
            t
            for t in templates
            if "preview" in str(t.uri_template)
            and str(t.uri_template).startswith("twplus://")
        )
        assert preview_template.mime_type == "text/html"


COMPONENT_PATH = "twplus://components/Application UI/Forms/Input Groups/With icon"


class TestComponentResources:
    """Test the twplus:// component resource templates."""

    @pytest.mark.asyncio
    async def test_templates(self, mcp_server):
        templates = await mcp_server.list_resource_templates()
        assert {str(t.uri_template) for t in templates} == {
            "twplus://components/{product}/{category}/{subcategory}/{component}"
            "/{framework}/{tailwind_version}/{mode}",
            "twplus://components/{product}/{category}/{subcategory}/{component}"
            "/{framework}/{tailwind_version}/{mode}/preview",
        }

    @pytest.mark.asyncio
    async def test_read_code_as_json(self, mcp_server):
        """The client percent-encodes the spaces in the name levels."""
        async with Client(mcp_server) as client:
            contents = await client.read_resource(f"{COMPONENT_PATH}/html/4/light")

        component = json.loads(contents[0].text)
        assert component["full_name"] == "Application UI.Forms.Input Groups.With icon"
        assert component["framework"] == "html"
        assert component["tailwind_version"] == "4"
        assert component["mode"] == "light"
        assert component["code"] == '<input class="form-input" type="text">'

    @pytest.mark.asyncio
    async def test_read_preview(self, mcp_server):
        async with Client(mcp_server) as client:
            contents = await client.read_resource(
                f"{COMPONENT_PATH}/html/4/light/preview"
            )
        assert contents[0].text == "<div>Input with icon preview</div>"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("uri", "message"),
        [
            (f"{COMPONENT_PATH}/svelte/4/light", "'svelte' is not a valid Framework"),
            (f"{COMPONENT_PATH}/html/5/light", "'5' is not a valid TailwindVersion"),
            (
                "twplus://components/Application UI/Forms/Input Groups/Missing/html/4/light",
                "not found",
            ),
            (
                "twplus://components/Ecommerce/Components/Product Lists/Simple/html/4/light",
                "must use mode='none'",
            ),
            (f"{COMPONENT_PATH}/html/4/none", "cannot use mode='none'"),
            (f"{COMPONENT_PATH}/html/4/none/preview", "cannot use mode='none'"),
        ],
    )
    async def test_read_errors(self, mcp_server, uri, message):
        with pytest.raises(ResourceError, match=message):
            await mcp_server.read_resource(uri)

    def test_warns_about_unaddressable_names(self, data_file, tmp_path, caplog):
        """The sample data has one three-level name, which no template can address."""
        with TailwindPlus(data_file, cache_dir=str(tmp_path)) as tailwind_plus:
            create_server(tailwind_plus)

        assert "1 component names" in caplog.text
        assert "Marketing.Hero Sections.Centered" in caplog.text

    def test_warns_about_names_containing_slash(
        self, sample_mcp_data, tmp_path, caplog
    ):
        """A '/' in a level would split it across URI path segments."""
        input_groups = sample_mcp_data["tailwindplus"]["Application UI"]["Forms"][
            "Input Groups"
        ]
        input_groups["With prefix/suffix"] = {
            **input_groups["With icon"],
            "name": "With prefix/suffix",
        }
        path = tmp_path / "slash-data.json"
        path.write_text(json.dumps(sample_mcp_data))

        with TailwindPlus(str(path), cache_dir=str(tmp_path)) as tailwind_plus:
            create_server(tailwind_plus)

        assert "2 component names" in caplog.text
        assert "Application UI.Forms.Input Groups.With prefix/suffix" in caplog.text


CODE_TEMPLATE = ResourceTemplateReference(
    type="ref/resource",
    uri="twplus://components/{product}/{category}/{subcategory}/{component}"
    "/{framework}/{tailwind_version}/{mode}",
)
PREVIEW_TEMPLATE = ResourceTemplateReference(
    type="ref/resource",
    uri=f"{CODE_TEMPLATE.uri}/preview",
)
INPUT_GROUP_LEVELS = {
    "product": "Application UI",
    "category": "Forms",
    "subcategory": "Input Groups",
}


class TestResourceTemplateCompletion:
    """Test argument completion for the twplus:// resource templates."""

    @pytest.mark.asyncio
    async def test_completions_capability(self, mcp_server):
        async with Client(mcp_server) as client:
            assert client.server_capabilities.completions is not None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("template", [CODE_TEMPLATE, PREVIEW_TEMPLATE])
    @pytest.mark.parametrize(
        ("argument", "typed", "context", "expected"),
        [
            ("product", "", None, ["Application UI", "Marketing"]),
            ("product", "app", None, ["Application UI"]),
            ("category", "", {"product": "Application UI"}, ["Forms", "Navigation"]),
            (
                "subcategory",
                "groups",
                {"product": "Application UI", "category": "Forms"},
                ["Input Groups"],
            ),
            ("component", "w", INPUT_GROUP_LEVELS, ["With icon"]),
            ("category", "", None, []),
        ],
    )
    async def test_name_levels(
        self, mcp_server, template, argument, typed, context, expected
    ):
        """Each level completes from the levels chosen before it, matching typed
        text at the start first, then anywhere."""
        async with Client(mcp_server) as client:
            completion = await client.complete(
                template, {"name": argument, "value": typed}, context
            )
        assert completion.values == expected

    @pytest.mark.asyncio
    async def test_framework_and_tailwind_version(self, mcp_server):
        async with Client(mcp_server) as client:
            framework = await client.complete(
                CODE_TEMPLATE, {"name": "framework", "value": "r"}
            )
            tailwind_version = await client.complete(
                CODE_TEMPLATE, {"name": "tailwind_version", "value": ""}
            )
        assert framework.values == ["react"]
        assert tailwind_version.values == ["4", "3"]

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("context", "typed", "expected"),
        [
            ({"product": "Ecommerce"}, "", ["none"]),
            ({"product": "Marketing"}, "", ["light", "dark", "system"]),
            ({"product": "Marketing"}, "d", ["dark"]),
            (None, "", ["light", "dark", "system", "none"]),
        ],
    )
    async def test_mode_follows_chosen_product(
        self, mcp_server, context, typed, expected
    ):
        async with Client(mcp_server) as client:
            completion = await client.complete(
                CODE_TEMPLATE, {"name": "mode", "value": typed}, context
            )
        assert completion.values == expected

    @pytest.mark.asyncio
    async def test_project_settings_are_offered_first(self, data_file, tmp_path):
        """A client that preselects the first suggestion fills in the project's
        settings."""
        with TailwindPlus(data_file, cache_dir=str(tmp_path)) as tailwind_plus:
            server = create_server(
                tailwind_plus,
                project_framework=Framework.REACT,
                project_tailwind_version=TailwindVersion.V3,
                project_mode=Mode.SYSTEM,
            )
            async with Client(server) as client:
                framework = await client.complete(
                    CODE_TEMPLATE, {"name": "framework", "value": ""}
                )
                tailwind_version = await client.complete(
                    CODE_TEMPLATE, {"name": "tailwind_version", "value": ""}
                )
                themed_mode = await client.complete(
                    CODE_TEMPLATE,
                    {"name": "mode", "value": ""},
                    {"product": "Marketing"},
                )
                ecommerce_mode = await client.complete(
                    CODE_TEMPLATE,
                    {"name": "mode", "value": ""},
                    {"product": "Ecommerce"},
                )

        assert framework.values == ["react", "html", "vue"]
        assert tailwind_version.values == ["3", "4"]
        assert themed_mode.values == ["system", "light", "dark"]
        assert ecommerce_mode.values == ["none"]

    @pytest.mark.asyncio
    async def test_other_template_gets_no_completions(self, mcp_server):
        other = ResourceTemplateReference(type="ref/resource", uri="other://{name}")
        async with Client(mcp_server) as client:
            completion = await client.complete(other, {"name": "name", "value": ""})
        assert completion.values == []


class TestMCPServerIntegration:
    """Test end-to-end server functionality."""

    @pytest.mark.asyncio
    async def test_tool_integration(self, mcp_server):
        """Test that tools work together correctly."""
        async with Client(mcp_server) as client:
            # First, get all component names
            list_result = await client.call_tool("list_component_names", {})
            assert len(list_result.content) == 1

            all_names = json.loads(list_result.content[0].text)

            # Then try to get each component
            for name in all_names:
                get_result = await client.call_tool(
                    "get_component_by_full_name",
                    {
                        "full_name": name,
                        "framework": "html",
                        "tailwind_version": "4",
                        "mode": "none" if name.startswith("Ecommerce") else "light",
                    },
                )
                assert len(get_result.content) == 1

                component_data = json.loads(get_result.content[0].text)
                assert component_data["full_name"] == name
                assert component_data["code"] != ""

    @pytest.mark.asyncio
    async def test_search_returns_valid_components(self, mcp_server):
        """Test that search results can be retrieved."""
        async with Client(mcp_server) as client:
            # Search for components
            search_result = await client.call_tool(
                "search_component_names", {"search_term": "Application UI"}
            )
            assert len(search_result.content) == 1

            search_names = [
                r["full_name"] for r in json.loads(search_result.content[0].text)
            ]

            # Verify each search result can be retrieved
            for name in search_names:
                get_result = await client.call_tool(
                    "get_component_by_full_name",
                    {
                        "full_name": name,
                        "framework": "html",
                        "tailwind_version": "4",
                        "mode": "none" if name.startswith("Ecommerce") else "light",
                    },
                )
                assert len(get_result.content) == 1

                component_data = json.loads(get_result.content[0].text)
                assert component_data["full_name"] == name

                # Verify component has expected structure
                assert isinstance(component_data["code"], str)
                assert len(component_data["code"]) > 0
                assert component_data["version"] == "test-server-2025-07-15"
                assert component_data["name"] is not None


class TestMissingDataFile:
    """Test a server whose components are not downloaded yet."""

    @pytest.fixture
    def missing_file(self, tmp_path):
        return tmp_path / "later" / "components.json"

    @pytest.fixture
    def waiting_server(self, missing_file, tmp_path, monkeypatch):
        monkeypatch.setattr(server_module, "_DATA_FILE_CHECK_SECONDS", 0.01)
        with TailwindPlus(
            str(missing_file),
            cache_dir=str(tmp_path / "cache"),
            missing_data_file_message="Download it",
        ) as tailwind_plus:
            yield create_server(tailwind_plus)

    @staticmethod
    def _download(data_file, missing_file):
        missing_file.parent.mkdir()
        os.replace(data_file, missing_file)

    @pytest.mark.asyncio
    async def test_lists_nothing(self, waiting_server):
        assert waiting_server.instructions == "Download it"
        extensions = [SkillsClientExtension()]
        async with Client(waiting_server, extensions=extensions) as client:
            assert await client.list_tools() == []
            assert await client.list_resources() == []
            assert await client.list_resource_templates() == []
            assert await client.list_skills() == []
            assert (await client.list_tools_mcp()).ttl_ms != 300_000

    @pytest.mark.asyncio
    async def test_subscribed_clients_are_told_of_the_tools(
        self, waiting_server, data_file, missing_file
    ):
        extensions = [SkillsClientExtension()]
        async with Client(waiting_server, extensions=extensions) as client:
            async with client.listen(tools_list_changed=True) as subscription:
                self._download(data_file, missing_file)
                async with asyncio.timeout(10):
                    await anext(aiter(subscription))
            assert await client.list_tools()
            assert await client.list_resources()
            assert await client.list_resource_templates()
            assert await client.list_skills()
        assert "search_component_names" in waiting_server.instructions

    @pytest.mark.asyncio
    async def test_clients_with_a_handshake_are_told_of_the_tools(
        self, waiting_server, data_file, missing_file
    ):
        told = asyncio.Event()

        class Handler(MessageHandler):
            async def on_tool_list_changed(self, message):
                told.set()

        async with Client(
            waiting_server, mode="legacy", message_handler=Handler()
        ) as client:
            assert await client.list_tools() == []
            self._download(data_file, missing_file)
            async with asyncio.timeout(10):
                await told.wait()
            assert await client.list_tools()


class TestSkills:
    """Test the skills the server provides."""

    @pytest.mark.asyncio
    async def test_skills_are_listed_and_readable(self, mcp_server):
        async with Client(mcp_server, extensions=[SkillsClientExtension()]) as client:
            entries = await client.list_skills()
            skills = [await client.read_skill(entry.uri) for entry in entries]

        assert sorted(skill.name for skill in skills) == [
            "build-tailwindplus-page",
            "update-tailwindplus-components",
        ]

    @pytest.mark.asyncio
    async def test_skills_name_tools_that_exist(self, mcp_server):
        """The tools a skill tells the model to call are the server's."""
        async with Client(mcp_server, extensions=[SkillsClientExtension()]) as client:
            tool_names = {tool.name for tool in await client.list_tools()}
            skills = [
                await client.read_skill(entry.uri)
                for entry in await client.list_skills()
            ]

        for skill in skills:
            text = skill.files["SKILL.md"].decode()
            named = set(re.findall(r"`((?:list|get|search|find)_\w+)`", text))
            assert named
            assert named <= tool_names
