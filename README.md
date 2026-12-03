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

## Project briefs

Projects group existing memories without copying them. Link a memory as a decision, an open question, or a next step, and add standalone project notes:

```sh
memory-hub project create "Website launch"
memory-hub project link "Website launch" 12 --kind decision
memory-hub project link "Website launch" 18 --kind question
memory-hub project note "Website launch" "Ask design for the final screenshots"
memory-hub project list
memory-hub project brief "Website launch" --format markdown --out launch.md
```

The link command prints the project item ID. Resolve an answered question or completed next step with `memory-hub project resolve "Website launch" <item-id>`. A brief shows decisions, unresolved questions, unfinished next steps, and notes, with links to each original memory ID. Use `--format text` for a readable terminal brief or `--format markdown` to export Markdown. Project commands share the memory database; pass `--db PATH` to select one explicitly.

Run a persistent SQLite walkthrough with:

```sh
python -m memory_hub.projects demo --db /tmp/memory-projects.sqlite --out /tmp/project-brief.md
```

Use `memory-hub --help` or `memory-hub <command> --help` to see all options. Database-backed commands support `--db PATH` to select a database explicitly. The memory-note demo uses a temporary database; the project walkthrough above keeps its chosen SQLite database so you can reopen and update the brief.

## People and follow-ups

People notes share the memory database. Each person has a stable ID, and meeting notes can link to existing memory records. The example uses a fresh temporary SQLite database and creates two linked meetings.

The installed CLI exposes the same operations under `memory-hub people`.

```sh
DB=$(mktemp)
trap 'rm -f "$DB"' EXIT
TODAY=$(python -c 'from datetime import date; print(date.today().isoformat())')
TOMORROW=$(python -c 'from datetime import date, timedelta; print((date.today() + timedelta(days=1)).isoformat())')

uv run memory-hub --db "$DB" add "Discussed launch timing with Ada" --json
uv run memory-hub --db "$DB" add "Reviewed the draft with Grace" --json
uv run python -m memory_hub.people --db "$DB" add "Ada Lovelace"
uv run python -m memory_hub.people --db "$DB" add "Grace Hopper"
uv run python -m memory_hub.people --db "$DB" note 1 "Agreed to send Ada the launch outline" --memory-id 1 --follow-up "$TODAY" --commitment "Send launch outline"
uv run python -m memory_hub.people --db "$DB" note 2 "Reviewed Grace's draft" --memory-id 2 --follow-up "$TOMORROW" --commitment "Share review notes"
uv run python -m memory_hub.people --db "$DB" agenda
uv run python -m memory_hub.people --db "$DB" complete 1
uv run python -m memory_hub.people --db "$DB" show 1
```

The memory and person IDs printed by the add commands are linked by `note --memory-id`. `agenda` lists overdue, due today, and upcoming commitments. `complete` marks a commitment done, and `reschedule FOLLOW_UP_ID YYYY-MM-DD` moves its due date.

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

The server provides `remember(content, tags)`, `search(query, tag, limit)`, `get(note_id)`, and `forget(note_id)`, plus `person(person_id)` and `follow_up_agenda(on)` for the people notebook and `project_link(project, memory_id, kind)` and `project_brief(project)` for project briefs. Person lookup includes its notes, linked memories, and commitments; project links point to existing memories in the same local database. To select a different local database for the MCP process, add an `env` entry to the server configuration:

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
