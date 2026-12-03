# Personal Memory Hub

Personal Memory Hub is a local-first notes library for decisions, preferences, and details you want to find later. It stores notes in SQLite, indexes them with FTS5, and makes the same notes available from the terminal and MCP clients.

## Install

Install the `memory-hub` command with uv:

```sh
uv tool install git+https://github.com/zhyzx35607/personal-memory-hub.git
memory-hub --help
```

For a checkout, run commands with `uv run` from the repository root. The guided demo uses a real temporary SQLite database and leaves your personal database untouched:

```sh
uv run memory-hub demo
```

## Quickstart

```sh
memory-hub add "The staging deploy window is Tuesday at 10" --tag work
memory-hub search "staging deploy"
memory-hub show <note-id>
memory-hub edit <note-id> "The staging deploy window is Tuesday at 11"
memory-hub delete <note-id>
```

`add` prints the note identifier for direct access with `show`, `edit`, and `delete`. Use `--tag` to label notes. Search supports full-text terms, `--tag`, `--after YYYY-MM-DD`, and `--before YYYY-MM-DD` filters. Add `--json` to add, search, show, edit, delete, or import commands for machine-readable results.

Import a Markdown file or a directory of Markdown files with:

```sh
memory-hub import-markdown ./notes/
```

Each Markdown file becomes one note. YAML frontmatter can provide its title and tags. Without a title, the importer uses the first heading or the filename.

Use `memory-hub --help` or `memory-hub <command> --help` to see all options. Database-backed commands support `--db PATH` to select a database explicitly. The demo always uses its own temporary database.

## Local storage

The default database is `${XDG_DATA_HOME:-~/.local/share}/memory-hub/memory.db`. Notes remain on the machine running the command. Set `MEMORY_HUB_DB` to choose a specific local database, set `XDG_DATA_HOME` to choose a data directory, or pass `--db PATH` for an individual command. `MEMORY_HUB_DB` takes precedence over the XDG default.

## MCP client

Start the stdio MCP server with:

```sh
uv run memory-hub mcp
```

For Claude Desktop, add this entry to its MCP server configuration and replace the project path with the absolute path to your checkout:

```json
{
  "mcpServers": {
    "memory-hub": {
      "command": "uv",
      "args": [
        "run",
        "--project",
        "/absolute/path/to/personal-memory-hub",
        "memory-hub",
        "mcp"
      ]
    }
  }
}
```

The server provides `remember(content, tags)`, `search(query, tag, limit)`, `get(note_id)`, and `forget(note_id)`. It uses the same local database as the CLI. To select a different local database for the MCP process, add an `env` entry to the server configuration:

```json
"env": {
  "MEMORY_HUB_DB": "/absolute/path/to/memory.db"
}
```

## Development

```sh
uv sync --dev
uv run pytest
```
