# Personal Memory Hub

Personal Memory Hub is a local-first memory library for decisions, preferences, and details you want to find later. It stores notes and inbox items in SQLite, indexes their text and linked people/projects with FTS5, and makes the same records available from the terminal, browser/API, and MCP clients.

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

## Capture inbox and daily review

Capture thoughts without choosing where they belong yet. Text, URLs, and standard input are accepted; repeat `--tag` to add tags and use `--source` or `--source-url` to keep source metadata.

```sh
memory-hub capture "Decide on the new backup policy" --tag work && memory-hub review --date today
memory-hub capture https://example.com/backup-guide --tag reading
printf 'Ask Maya about the migration plan\n' | memory-hub capture --tag work --source meeting
```

The review lists open items from the selected day with related memories and lets you edit, retag, archive, or promote each item. Promoting turns it into a searchable memory while preserving its capture date, tags, and source URL. In the browser, open `/inbox` after starting `memory-hub serve`; inbox operations are also available through the JSON API and MCP tools.

Run the full capture, review, promote, and search flow in a temporary SQLite database:

```sh
DB=$(mktemp ./memory-hub-inbox.XXXXXX)
trap 'rm -f "$DB"' EXIT
memory-hub --db "$DB" capture "Decide on the new backup policy" --tag work
memory-hub --db "$DB" review --date today --json
memory-hub --db "$DB" review --date today --promote 1
memory-hub --db "$DB" search "new backup policy" --tag work
```

`add` prints the note identifier for direct access with `show`, `edit`, and `delete`. Add linked context when saving a record:

```sh
memory-hub add "Launch decision: ship Friday" --project demo --person "Ada Lovelace" --tag decision
memory-hub add "Ask Sam to review the checklist" --inbox --project demo --person Sam
```

Search accepts a natural-language phrase or keywords, highlights why each result matched, and supports `--tag`, `--person`, `--project`, `--after YYYY-MM-DD`, and `--before YYYY-MM-DD`. Add `--timeline` to group cards by date and include nearby events. Add `--json` for machine-readable cards with linked record actions.

```sh
memory-hub search "launch decision" --project demo --person "Ada Lovelace" --timeline
```

Import a Markdown file or a directory of Markdown files with:

```sh
memory-hub import-markdown ./notes/
```

Each Markdown file becomes one note. YAML frontmatter can provide its title and tags. Without a title, the importer uses the first heading or the filename.

Preview a normalized JSONL archive or ChatGPT `conversations.json` export, then save the conversations you choose. Repeat `--conversation ID` to import several at once. Imported messages keep their speaker labels, available dates, and readable boundaries, and the saved record opens with `show` and appears in search.

```sh
memory-hub import-chat preview ./conversations.jsonl
memory-hub import-chat apply ./conversations.jsonl --conversation planning --conversation launch-review
memory-hub search "launch review"
```

See [the conversation import format guide](examples/CONVERSATION_IMPORT.md) for the JSONL shape and ChatGPT branch selection.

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

## Context packs

Context packs turn selected memories into an editable briefing for another AI session. In the browser, open **Context packs**, search memories, add and reorder sources, edit the project background, decisions, constraints, and open questions, then save a named pack. The preview is the exact Markdown used by copy and download. Edits belong to the pack and do not change the original memories; each source remains linked to its record and any original URL.

The CLI can create a pack from existing memory IDs, reopen it, and export its saved Markdown:

```sh
memory-hub --db ./memory.db context-pack save "Website launch" \
  --memory-id 12 --memory-id 18 --word-target 350 \
  --background "We are preparing the public launch."
memory-hub --db ./memory.db context-pack show "Website launch"
memory-hub --db ./memory.db context-pack export "Website launch" --out launch-context.md
```

`context-pack list` shows saved packs. Repeat `--memory-id` to set source order, and use `--id` with `save` to update a pack's section text or word target.

The synthetic walkthrough seeds a real SQLite database, saves and edits a pack, reopens the database, and exports the saved content:

```sh
python -m memory_hub.context_packs demo --database .smoke/context-packs.sqlite --out .smoke/project-context.md
```

The browser also exposes `GET /api/context-packs`, `GET /api/context-packs/{id}`, and `POST /api/context-packs`; the Markdown download is available at `/api/context-packs/{id}/markdown`. MCP clients can call `context_packs_list()` to discover saved packs and `context_pack(pack_id_or_name)` to retrieve the same rendered Markdown shown in the browser and CLI.

Use `memory-hub --help` or `memory-hub <command> --help` to see all options. Database-backed commands support `--db PATH` to select a database explicitly. The memory-note demo uses a temporary database; the project walkthrough above keeps its chosen SQLite database so you can reopen and update the brief.

## People and follow-ups

People pages share the memory database. Each person has a stable ID, a display name, aliases, explicitly linked memories, chronological meeting notes, and pinned notes you can edit. Meeting notes are attributed memory records, with a source link back to the ordinary memory detail page. Linking or unlinking a memory never edits or deletes its source record.

Create a page, link an existing memory, and look up the person by an alias before a meeting:

```sh
memory-hub people add "Ada Lovelace" --display-name "Ada" --alias Countess
memory-hub people link 1 12
memory-hub people note 1 "Agreed to send the launch outline" --memory-id 12 --pin
memory-hub people show Countess
memory-hub people edit 1 --display-name "Ada Lovelace" --alias "A. Lovelace"
memory-hub people edit-note 1 "Agreed to send the revised launch outline"
memory-hub people unlink 1 12
```

Use `memory-hub people find ALIAS` to search names and aliases. The memory search filter also accepts person aliases, for example `memory-hub search "launch outline" --person Countess`. Existing follow-up commands remain available through `people note --follow-up`, `agenda`, `complete`, and `reschedule`.

In the web app, open `/people` to create and find people pages, edit display names and aliases, link or unlink memories, and edit or pin meeting notes. The API provides `GET /api/people?q=...`, `GET /api/people?name=...`, and `GET /api/people/{id}`. Use `POST /api/people` to create a page, `POST /api/people/{id}` to edit its display name and aliases, `POST /api/people/{id}/link` or `/unlink` to manage explicit links, and `POST /api/people/{id}/notes` to add a meeting note.

MCP provides `people_find(query)`, `person_lookup(name)`, `person(person_id)`, `person_link_memory`, `person_unlink_memory`, `person_note`, and `person_note_edit` for the same linked page data and source records.

The installed CLI exposes these operations under `memory-hub people`.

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

## Person and project profiles

Profiles gather linked memories into a timeline with tags, source links, and related people or projects. They keep aliases and display corrections in profile settings, leaving the original memory records intact. The bundled database includes Ada Chen's profile workflow:

```sh
MEMORY_HUB_DB=examples/demo.sqlite3 memory-hub search "Ada Chen launch" --person "Ada Chen"
MEMORY_HUB_DB=examples/demo.sqlite3 memory-hub profile --name "Ada Chen" --export build/ada.md
MEMORY_HUB_DB=examples/demo.sqlite3 memory-hub profile --name "Ada Chen" --format json
```

Use `--kind person` or `--kind project` when a name could refer to either type. Set aliases with repeatable `--alias`, pin or hide linked memories with repeatable `--pin MEMORY_ID` and `--hide MEMORY_ID`, and correct the displayed name or summary with repeatable `--correct name=VALUE` or `--correct summary=VALUE`. Empty values such as `--correct summary=` clear a correction. Clear saved aliases, pins, or hidden memories with `--clear-aliases`, `--clear-pinned`, or `--clear-hidden`. These options update profile settings while preserving source notes.

The CLI can export Markdown or JSON with `--format`. The browser opens profiles at `/profiles/person/Ada%20Chen` or `/profiles/project/Memory%20Profiles`. The API looks up profiles with `GET /api/profiles?name=Ada%20Chen&kind=person`, updates overrides with `POST /api/profiles` using a JSON body containing `name`, `kind`, and any of `aliases`, `pinned`, `hidden`, or `corrections`, and exports with `GET /api/profiles/export?name=Ada%20Chen&kind=person&format=markdown`. MCP exposes the same lookup and update through `profile` and Markdown/JSON export through `export_profile`.

## Personal timeline

Open **Timeline** in the browser to browse memories by capture date or by when an event happened. Open any memory and edit its occurrence date on the detail page, or use `memory-hub edit ID --occurrence-date YYYY-MM-DD`. Clear it with `memory-hub edit ID --clear-occurrence-date`. The occurrence date is optional and does not change when the memory was captured.

The CLI accepts date ranges, repeatable tag filters, and a text query. Use Markdown output for a year-in-review document:

```sh
memory-hub timeline --basis occurrence --after 2025-01-01 --before 2025-12-31 --tag travel
memory-hub timeline "launch" --basis occurrence --after 2025-01-01 --before 2025-12-31 \
  --format markdown --out 2025-review.md
```

`--basis capture` uses the saved capture date. `--basis occurrence` uses the optional occurrence date and falls back to the capture date for memories without one. Timeline groups run in chronological order, and each Markdown entry links to `/records/{id}` when opened through the local web app.

`GET /api/timeline` accepts `q`, repeatable `tag`, `after`, `before`, and `basis=capture|occurrence`. Each result includes its effective date and whether that date came from the occurrence or capture date. Set or clear a date with `POST /api/records/{id}/occurrence-date` and a JSON body such as `{"occurrence_date":"2020-04-12"}` or `{"occurrence_date":null}`.

## Browser and API

Open the local search and daily review pages with:

```sh
memory-hub serve
```

It listens on `http://127.0.0.1:8000`. Search results show highlighted context, nearby timeline events, linked people/projects, and a source-record link. Visit `/inbox` to capture and review open items, with related memories and edit, tag, archive, and promote actions. The server exposes `GET /api/search`, `GET /api/timeline`, and `GET /api/records/{id}` plus `POST /api/inbox`, `GET /api/inbox?date=today`, and `GET /api/inbox/{id}`. Use `POST /api/inbox/{id}/edit`, `/tag`, `/archive`, or `/promote` to process an item. Search endpoints accept `q`, repeatable `tag`, `person`, `project`, `after`, `before`, and `limit` query parameters.

Use `memory-hub --help` or `memory-hub <command> --help` to see all options. Database-backed commands support `--db PATH` to select a database explicitly. The memory-note demo uses a temporary database; the project walkthrough above keeps its chosen SQLite database so you can reopen and update the brief.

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

The server provides `remember`, `search`, `timeline`, `get`, and `forget`, plus `capture`, `review_inbox`, `edit_inbox`, `tag_inbox`, `archive_inbox`, and `promote_inbox` for inbox processing. It also provides `person(person_id)` and `follow_up_agenda(on)` for the people notebook and `project_link(project, memory_id, kind)` and `project_brief(project)` for project briefs. Search and timeline return concise cards with match context, nearby events, and a `get` source action. Person lookup includes its notes, linked memories, and commitments; project links point to existing memories in the same local database. To select a different local database for the MCP process, add an `env` entry to the server configuration:

```json
"env": {
  "MEMORY_HUB_DB": "/absolute/path/to/memory.db"
}
```

## Development

```sh
uv sync --dev
uv run ruff check
uv run pytest
```

The bundled SQLite walkthrough exercises ranking, linked filters, timeline context, restart persistence, source navigation, and inbox review. It includes an open inbox item dated 2025-03-05; inspect it with `memory-hub --db examples/demo.sqlite3 review --date 2025-03-05`.

Run the real installed CLI, HTTP API, people page, and MCP transport against a temporary SQLite database with `python scripts/smoke-people-pages.py` inside the synced project environment.

```sh
MEMORY_HUB_DB=examples/demo.sqlite3 PYTHONPATH=src python3 -m memory_hub search "launch decision" --project demo --timeline
MEMORY_HUB_DB=examples/demo.sqlite3 PYTHONPATH=src python3 -m memory_hub search "launch decision" --project demo --after 2025-03-05 --before 2025-03-06 --timeline
MEMORY_HUB_DB=examples/demo.sqlite3 PYTHONPATH=src python3 -m memory_hub show 2
```

The CLI opens a new SQLite connection for each command, so running the search again after process exit verifies that the indexed records persisted. For browser navigation, run `MEMORY_HUB_DB=examples/demo.sqlite3 PYTHONPATH=src python3 -m memory_hub serve` and open a result's **Open source record** link.
