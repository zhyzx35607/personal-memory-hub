# Markdown bundle export validation

Date: 2026-12-09

The configured local memory database (`/root/.local/share/memory-hub/memory.db`)
contained 0 memories. To avoid using personal data, the multi-record checks used
temporary local SQLite databases populated with fictional records.

- **CLI:** Exported 2 selected memories with `export-markdown 1 2`, adding a
  separate personal note for each. The generated Markdown passed 11 content
  checks, including the bundle heading, both memory titles, sorted tags, both
  export notes, each original URL (including a query string), and the record
  bodies. The output was `/tmp/memory-hub-round2-export.md`.
- **Web:** Posted 2 selected memory IDs and personal notes to
  `/api/markdown-bundle` using the local HTTP server and a temporary SQLite
  database. The generated download passed checks for its Markdown content type
  and filename, bundle and record titles, tags, both notes, record bodies, and
  original URLs. This path is covered by
  `tests/test_markdown_bundle_web.py::test_search_selected_memories_download_as_markdown_bundle`.

No real memory content was exported into the repository.
