# Development

```bash
uv sync                                                          # Install dependencies
uv run mcp-tailwindplus --tailwindplus-data /path/to/data.json   # Run the server
uv run pytest                                                    # Run the tests
uv run ruff format .                                             # Format
uv run ruff check . --fix                                        # Lint
```

Continuous integration runs the tests on Linux, macOS and Windows. [CLAUDE.md](CLAUDE.md) describes
the architecture.

## Using the server while developing it

To use the server in Claude Code inside this project, create `.mcp.json` in the project root. Git
ignores this file, because it holds the path to your own data file:

```json
{
  "mcpServers": {
    "tailwindplus": {
      "type": "stdio",
      "command": "uv",
      "args": ["run", "mcp-tailwindplus"],
      "env": {
        "MCP_TAILWINDPLUS_DATA": "${MCP_TAILWINDPLUS_DATA:-/path/to/data.json}"
      }
    },
    "fastmcp_documentation": {
      "type": "http",
      "url": "https://gofastmcp.com/mcp"
    },
    "mcp_specification": {
      "type": "http",
      "url": "https://modelcontextprotocol.io/mcp"
    }
  }
}
```

Claude Code uses `MCP_TAILWINDPLUS_DATA` from the shell if it is set, and otherwise the path after
`:-`. To use another data file for one session, set the variable when starting Claude Code:

```bash
MCP_TAILWINDPLUS_DATA=/path/to/other-data.json claude
```

The other two servers give Claude Code the FastMCP documentation and the MCP specification.

## Using a development version in another project

Run this in the other project:

```bash
claude mcp add -s project tailwindplus -- uv --directory /absolute/path/to/mcp-tailwindplus run mcp-tailwindplus --tailwindplus-data /path/to/data.json
```

## Calling the tools by hand

To call the tools and read the schemas, use the
[MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector):

```bash
MCP_TAILWINDPLUS_DATA=/path/to/data.json npx @modelcontextprotocol/inspector uv run mcp-tailwindplus
```

## Building the Claude Desktop extension

```bash
uv run desktop-extension/build.py
```

This writes `dist/mcp-tailwindplus.mcpb`, an
[MCP bundle](https://github.com/modelcontextprotocol/mcpb) of the working tree, including
uncommitted changes. To test it, double-click it. Publishing a release on GitHub runs a workflow
that builds the bundle and attaches it to the release.
