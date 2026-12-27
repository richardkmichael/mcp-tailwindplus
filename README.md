# TailwindPlus MCP Server

An [MCP](https://modelcontextprotocol.io/) server that lists, searches and returns
[TailwindPlus](https://tailwindcss.com/plus) UI components from a data file on your computer. An MCP
client such as Claude Code can use it to find a component, read its HTML, React or Vue code, and
identify the components already used in a project.

## Requirements

- A TailwindPlus components JSON file. The components are licensed content, so the file is not part
  of this project. With a TailwindPlus account, create the file with the
  [TailwindPlus Downloader](https://github.com/richardkmichael/tailwindplus-downloader).
- [`uv`](https://docs.astral.sh/uv/getting-started/installation/), which provides `uvx`.

## Installation

### Claude Code

```bash
claude mcp add tailwindplus -- uvx git+https://github.com/richardkmichael/mcp-tailwindplus@latest --tailwindplus-data /path/to/tailwindplus-components.json
```

To set the project's framework, Tailwind CSS version and theme mode, add
[project settings](#project-settings) to the end of the command, for example
`--framework react --tailwind-version 4 --mode system`.

### Shared team configuration

To share the configuration with a team, add the server with project scope, and take the path of the
data file from an environment variable:

```bash
claude mcp add -s project tailwindplus -e 'MCP_TAILWINDPLUS_DATA=${MCP_TAILWINDPLUS_DATA}' -- uvx git+https://github.com/richardkmichael/mcp-tailwindplus@latest --framework react --tailwind-version 4 --mode system
```

The single quotes keep the shell from replacing the variable, so the `.mcp.json` file that Claude
Code writes holds no path and can be committed. Each developer sets `MCP_TAILWINDPLUS_DATA` to the
path of their own data file before starting Claude Code.

### Other clients

Most MCP clients accept this configuration:

```json
{
  "mcpServers": {
    "tailwindplus": {
      "command": "uvx",
      "args": [
        "git+https://github.com/richardkmichael/mcp-tailwindplus@latest",
        "--tailwindplus-data",
        "/path/to/tailwindplus-components.json"
      ]
    }
  }
}
```

### Claude Desktop

A custom connector in Claude Desktop needs an HTTPS URL that is not on `localhost`. Run the server
over HTTP, and open a tunnel to it with [ngrok](https://ngrok.com/):

```bash
# Terminal 1: serve over HTTP, and accept the requests that the tunnel forwards
uvx git+https://github.com/richardkmichael/mcp-tailwindplus@latest --tailwindplus-data /path/to/tailwindplus-components.json --transport http --allowed-host "*.ngrok-free.app" --allowed-host "*.ngrok-free.dev"

# Terminal 2: open the tunnel
ngrok http 8000
```

Then, in Claude Desktop, open Settings > Connectors > Add custom connector, and add the URL that
ngrok shows, followed by `/mcp`. For example, `https://<id>.ngrok-free.dev/mcp`.

If Claude Desktop reports HTTP 421, the server does not allow the tunnel's domain. Start it again
with that domain in `--allowed-host`.

Warning: the tunnel makes the server, and so your licensed TailwindPlus components, reachable by
anyone who has the URL, without authentication. Stop the tunnel when you are done.

Over HTTP, the server rejects requests whose `Host` header names anything other than its bind
address, `localhost`, or a host given with `--allowed-host`. This stops a web page from reaching a
local server through DNS rebinding. It does not protect a server behind a tunnel.

## Usage

Ask for components in your own words, for example:

```
> Find a TailwindPlus search input for the app header.
> Which TailwindPlus components is src/pages/Pricing.vue built from?
```

A component's full name has four levels separated by dots: product, category, subcategory and
component. For example, `Application UI.Forms.Input Groups.Input with leading icon`. The products
are `Application UI`, `Marketing` and `Ecommerce`.

Each component comes in three frameworks (`html`, `react`, `vue`) and two Tailwind CSS versions
(`3`, `4`). Application UI and Marketing components have the modes `light`, `dark` and `system`.
Ecommerce components have only the mode `none`.

The server tells the model to put a pair of comments around the code it adds, with the component's
name and data version:

```javascript
// Start: Application UI.Forms.Input Groups.Input with leading icon | v.2025-07-15-002529
// End: Application UI.Forms.Input Groups.Input with leading icon | v.2025-07-15-002529
```

Keep them, because they make later updates easier. The server can identify most components without
them, but only the comments record the version and where the component's code starts and ends.

## Configuration

| Option                     | Description                                                      |
| -------------------------- | ---------------------------------------------------------------- |
| `--tailwindplus-data PATH` | Path to the data file, unless `MCP_TAILWINDPLUS_DATA` is set.    |
| `--framework`              | The project's framework: `html`, `react` or `vue`.               |
| `--tailwind-version`       | The project's Tailwind CSS version: `3` or `4`.                  |
| `--mode`                   | The project's theme mode: `light`, `dark` or `system`.           |
| `--transport`              | `stdio` (default) or `http`.                                     |
| `--host`                   | Bind address for HTTP. The default is `127.0.0.1`.               |
| `--port`                   | Port for HTTP. The default is `8000`.                            |
| `--allowed-host HOST`      | Another host name or pattern that requests may name. Repeatable. |
| `--clear-cache`            | Remove all cache files and exit.                                 |
| `--debug`                  | Log debug messages, and print tracebacks for startup errors.     |

Four options can also be set with environment variables. The option is used when both are given, and
an empty variable counts as not set.

| Environment variable                | Option                |
| ----------------------------------- | --------------------- |
| `MCP_TAILWINDPLUS_DATA`             | `--tailwindplus-data` |
| `MCP_TAILWINDPLUS_FRAMEWORK`        | `--framework`         |
| `MCP_TAILWINDPLUS_TAILWIND_VERSION` | `--tailwind-version`  |
| `MCP_TAILWINDPLUS_MODE`             | `--mode`              |

### Project settings

`--framework`, `--tailwind-version` and `--mode` describe the project the components are for. They
have two effects:

- The server's instructions tell the model to use these values when it retrieves components, unless
  the user asks for something else.
- When a client completes a resource URI, the project's value is offered first.

Ecommerce components use the mode `none` whatever `--mode` is.

### Cache

The first time the server starts with a data file, it builds a SQLite cache in the user's cache
directory. This takes a few seconds, and tool calls wait until it is done. Later starts reuse the
cache. The server removes caches of data files that have changed or are gone, and `--clear-cache`
removes them all.

### Updating the data file

A running server moves to a new data file without a restart, whether the file is replaced or a
symbolic link to it is changed. The first tool call after the change starts the move. Calls return
the previous data until the new cache is ready, which takes a few seconds. If the new file is
invalid, the server keeps the previous data, and `list_tailwindplus_information` reports the
problem.

## Tools

All tools are read-only.

- `search_component_names`: Search by words in component names, visible text, named parts (icons, UI
  components, HTML elements, labeled sections) and category descriptions. Words may be partial.
  Results match every word, or any word when no component matches them all. Each result includes the
  component's text and parts.
- `list_component_names`: List all component names, or those under a branch such as
  `Application UI.Forms`.
- `get_component_by_full_name`: Return a component's code for a framework, Tailwind CSS version and
  mode, with the version of the data it came from. An unknown name returns suggestions.
- `get_component_preview_by_full_name`: Return a component's preview HTML. Clients that support MCP
  Apps, such as Claude Desktop, show the rendered preview in the conversation.
- `search_components_by_code`: Rank the components that one piece of code was most likely copied
  from, by its classes and elements. This also works after edits, or when only part was copied. Each
  result has its closest Tailwind CSS version and mode, and a similarity from 0 to 1.
- `find_components_in_code`: Find all the components in a file or page, also after edits. Each
  result has its closest Tailwind CSS version and mode, and the share of the component found, from 0
  to 1.
- `list_tailwindplus_information`: Return the data file's version, download date and component
  count.

## Skills

For clients that support skills from MCP servers, such as Claude Code, the server provides two. The
model loads them when a request calls for one, and Claude Code asks for approval first.

- `update-tailwindplus-components`: Update the components already in a project and keep the
  project's changes, or list the components it uses and which are out of date.
- `build-tailwindplus-page`: Build a page from components, starting from one of the complete page
  examples when one fits.

## Resources

Clients that support resource templates can read components by URI. Each level of the component's
name is one path segment:

```
twplus://components/{product}/{category}/{subcategory}/{component}/{framework}/{tailwind_version}/{mode}
```

That URI returns the code as JSON. The same URI followed by `/preview` returns the preview HTML.

For example, this URI gives the HTML code of
`Application UI.Forms.Input Groups.Input with leading icon` for Tailwind CSS 4 in light mode:

```
twplus://components/Application UI/Forms/Input Groups/Input with leading icon/html/4/light
```

The server completes each parameter for clients that ask, one name level at a time.

## Development

```bash
uv sync                                                          # Install dependencies
uv run mcp-tailwindplus --tailwindplus-data /path/to/data.json   # Run the server
uv run pytest                                                    # Run the tests
uv run ruff format .                                             # Format
uv run ruff check . --fix                                        # Lint
```

Continuous integration runs the tests on Linux, macOS and Windows. [CLAUDE.md](CLAUDE.md) describes
the architecture.

### Using the server while developing it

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

To use a development version in another project, run this in that project:

```bash
claude mcp add -s project tailwindplus -- uv --directory /absolute/path/to/mcp-tailwindplus run mcp-tailwindplus --tailwindplus-data /path/to/data.json
```

To call the tools and read the schemas by hand, use the
[MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector):

```bash
MCP_TAILWINDPLUS_DATA=/path/to/data.json npx @modelcontextprotocol/inspector uv run mcp-tailwindplus
```

## License

[MIT](LICENSE). The license covers this server, not the TailwindPlus components.
