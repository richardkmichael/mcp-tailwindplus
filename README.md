# TailwindPlus MCP Server

Search, preview and use [TailwindPlus](https://tailwindcss.com/plus) UI components from Claude and
other [MCP](https://modelcontextprotocol.io/) clients. Ask for a component in your own words, try it
in the conversation, and have its HTML, React or Vue code added to your project.

## Quick start

1. Install [`uv`](https://docs.astral.sh/uv/getting-started/installation/), which provides `uvx`.
2. Download the components with the
   [TailwindPlus Downloader](https://github.com/richardkmichael/tailwindplus-downloader), which
   needs Node.js. They are licensed content, so they are not part of this project, and it asks for
   your TailwindPlus login:

   ```bash
   npx github:richardkmichael/tailwindplus-downloader#latest
   ```

3. Add the server to Claude Code:

   ```bash
   claude mcp add tailwindplus -- uvx git+https://github.com/richardkmichael/mcp-tailwindplus@latest
   ```

For Claude Desktop, other clients and teams, see [Installation](#installation).

## Usage

Ask for what you need, for example:

```
> Show me the TailwindPlus command palettes.
> Add a TailwindPlus search input to the app header.
> Build a pricing page from TailwindPlus components.
> Which TailwindPlus components is src/pages/Pricing.vue built from?
> Update the TailwindPlus components in this project, and keep our changes.
```

### Interactive previews

In clients that support [MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview), such
as Claude Desktop, Claude on the web, VS Code and Cursor, a component's preview is shown in the
conversation as a working component. You can open its menus, type in its fields and filter its
command palette before you choose it.

Claude Code in a terminal does not show previews. It uses the same components as code.

### Component names

A component's full name has four levels separated by dots: product, category, subcategory and
component. For example, `Application UI.Forms.Input Groups.Input with leading icon`. The products
are `Application UI`, `Marketing` and `Ecommerce`.

Each component comes in three frameworks (`html`, `react`, `vue`) and two Tailwind CSS versions
(`3`, `4`). Application UI and Marketing components have the modes `light`, `dark` and `system`.
Ecommerce components have only the mode `none`.

### Comments in your code

The server tells the model to put a pair of comments around the code it adds, with the component's
name and data version:

```javascript
// Start: Application UI.Forms.Input Groups.Input with leading icon | v.2025-07-15-002529
// End: Application UI.Forms.Input Groups.Input with leading icon | v.2025-07-15-002529
```

Keep them, because they make later updates easier. The server can identify most components without
them, but only the comments record the version and where the component's code starts and ends.

## Skills

For clients that support skills from MCP servers, such as Claude Code, the server provides two. The
model loads them when a request calls for one, and Claude Code asks for approval first.

- `update-tailwindplus-components`: Update the components already in a project and keep the
  project's changes, or list the components it uses and which are out of date.
- `build-tailwindplus-page`: Build a page from components, starting from one of the complete page
  examples when one fits.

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
- `get_component_preview_by_full_name`: Return a component's preview HTML, which clients that
  support MCP Apps show as an [interactive preview](#interactive-previews).
- `search_components_by_code`: Rank the components that one piece of code was most likely copied
  from, by its classes and elements. This also works after edits, or when only part was copied. Each
  result has its closest Tailwind CSS version and mode, and a similarity from 0 to 1.
- `find_components_in_code`: Find all the components in a file or page, also after edits. Each
  result has its closest Tailwind CSS version and mode, and the share of the component found, from 0
  to 1.
- `list_tailwindplus_information`: Return the data file's version, download date and component
  count.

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

## Installation

Each setup needs `uv` and a data file, as described in [Quick start](#quick-start).

### Claude Code

<details>
<summary>Set up Claude Code</summary>

```bash
claude mcp add tailwindplus -- uvx git+https://github.com/richardkmichael/mcp-tailwindplus@latest
```

To set the project's framework, Tailwind CSS version and theme mode, add
[project settings](#project-settings) to the end of the command, for example
`--framework react --tailwind-version 4 --mode system`.

#### Plugin

The server is also a Claude Code plugin:

```
/plugin install tailwindplus --marketplace richardkmichael/mcp-tailwindplus
```

A plugin turned on for your claude.ai account, at
[claude.ai/customize/plugins](https://claude.ai/customize/plugins), also loads in Claude Code's cloud
sessions, which do not have the servers set up on your computer. Set `MCP_TAILWINDPLUS_DATA` in the
[cloud environment](https://code.claude.com/docs/en/cloud-environments) to a data file that its
sessions can read.

The plugin takes its settings from [environment variables](#configuration). Use it instead of a
server added with `claude mcp add`, not as well as one.

#### Shared team configuration

<details>
<summary>Set up a shared team configuration</summary>

To share the configuration with a team, add the server with project scope, and take the path of the
data file from an environment variable:

```bash
claude mcp add -s project tailwindplus -e 'MCP_TAILWINDPLUS_DATA=${MCP_TAILWINDPLUS_DATA}' -- uvx git+https://github.com/richardkmichael/mcp-tailwindplus@latest --framework react --tailwind-version 4 --mode system
```

The single quotes keep the shell from replacing the variable, so the `.mcp.json` file that Claude
Code writes holds no path and can be committed. Each developer sets `MCP_TAILWINDPLUS_DATA` to the
path of their own data file before starting Claude Code.

</details>

</details>

### Claude Desktop

<details>
<summary>Set up Claude Desktop</summary>

There are two ways to add the server. The configuration file is recommended, because it needs no
tunnel and does not make the server reachable from the internet.

#### Configuration file

Add the server to `claude_desktop_config.json`. To find the file, open Settings > Desktop app, click
Manage under Extensions, then click Edit Config, which shows the file in its folder. Older versions
have Edit Config under Settings > Developer. The folder is `~/Library/Application Support/Claude` on
macOS and `%APPDATA%\Claude` on Windows.

Open the file in a text editor. If it already has `mcpServers`, add only the `tailwindplus` entry to
it, and keep the rest of the file:

```json
{
  "mcpServers": {
    "tailwindplus": {
      "command": "uvx",
      "args": ["git+https://github.com/richardkmichael/mcp-tailwindplus@latest"]
    }
  }
}
```

Save the file, quit Claude Desktop and open it again.

#### Custom connector

A custom connector is added in the settings, without editing a file. Claude connects to it from
Anthropic's servers, not from your computer, so it needs a public HTTPS address. Run the server over
HTTP, and open a tunnel to it with [ngrok](https://ngrok.com/):

```bash
# Terminal 1: serve over HTTP, and accept the requests that the tunnel forwards
uvx git+https://github.com/richardkmichael/mcp-tailwindplus@latest --transport http --allowed-host "*.ngrok-free.app" --allowed-host "*.ngrok-free.dev"

# Terminal 2: open the tunnel
ngrok http 8000
```

Then open Settings > Connectors > Add custom connector, and add the URL that ngrok shows, followed
by `/mcp`. For example, `https://<id>.ngrok-free.dev/mcp`.

Warning: the tunnel makes the server, and so your licensed TailwindPlus components, reachable by
anyone who has the URL, without authentication. Stop the tunnel when you are done.

If Claude reports HTTP 421, the server does not allow the tunnel's domain. Start it again with that
domain in `--allowed-host`.

Over HTTP, the server rejects requests whose `Host` header names anything other than its bind
address, `localhost`, or a host given with `--allowed-host`. This stops a web page from reaching a
local server through DNS rebinding. It does not protect a server behind a tunnel.

</details>

### Other clients

<details>
<summary>Set up another client</summary>

Most clients that run MCP servers on your computer accept the JSON shown for Claude Desktop under
[Configuration file](#configuration-file), in their own configuration file.

Clients that connect to a URL, such as Claude on the web, need the HTTPS address described in
[Custom connector](#custom-connector).

</details>

## Configuration

| Option                     | Description                                                      |
| -------------------------- | ---------------------------------------------------------------- |
| `--tailwindplus-data PATH` | Path to the [data file](#data-file).                             |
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

### Data file

The data file is the JSON file of components that the downloader creates. Without
`--tailwindplus-data` or `MCP_TAILWINDPLUS_DATA`, the server uses the place where the downloader
saves it, from version 5:

| System       | Data file                                                |
| ------------ | -------------------------------------------------------- |
| Mac or Linux | `~/.local/share/tailwindplus-downloader/components.json` |
| Windows      | `%LOCALAPPDATA%\tailwindplus-downloader\components.json` |

If `XDG_DATA_HOME` is set, it replaces `~/.local/share`.

The server also starts before that file, or the one `MCP_TAILWINDPLUS_DATA` names, exists. It then
has no tools, and its instructions tell the model how to download the components, if you ask for
TailwindPlus:

- If the environment variables `TAILWINDPLUS_EMAIL` and `TAILWINDPLUS_PASSWORD` are set, which the
  downloader logs in with, the model runs the downloader itself and tells you so.
- Otherwise, the model gives you the command to run.

The tools appear once the components are downloaded, without a restart. A missing file named with
`--tailwindplus-data` is an error instead.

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

To update the components, run the download command again.

A running server moves to a new data file without a restart, whether the file is replaced or a
symbolic link to it is changed. The first tool call after the change starts the move. Calls return
the previous data until the new cache is ready, which takes a few seconds. If the new file is
invalid, the server keeps the previous data, and `list_tailwindplus_information` reports the
problem.

## Development

See [DEVELOPMENT.md](DEVELOPMENT.md).

## License

[MIT](LICENSE). The license covers this server, not the TailwindPlus components.
