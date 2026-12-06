# Web page snapshots

Capture a readable snapshot of a public article as a normal searchable memory. The snapshot keeps its source URL and capture time, includes an optional personal note and tags, and is labeled as saved text so it is clear that it does not update with the live page.

Start the browser interface with memory-hub serve, open the Capture page, paste a URL, preview the extracted title and text, then save with an optional note and tags.

The CLI previews the extracted page before saving. Add --yes to accept the preview without an interactive prompt:

    memory-hub capture-url https://example.com/article \
      --note "Useful background for the migration plan" \
      --tag reading --tag migration --yes

Without --yes, the CLI asks before it saves. Use --json to print the preview and saved memory as JSON. Search the captured text with the regular memory-hub search command.

Capture only fetches the URL the user submits over public HTTP(S). It does not access logged-in pages, bypass paywalls, or read browser profiles. --development-mode is intended for local fixture testing and allows loopback URLs; it should not be used for ordinary captures.

Run the end-to-end development smoke from the repository root:

    python scripts/smoke-web-capture.py

The smoke installs the CLI into $TMPDIR/venv when the active environment does not already provide memory-hub. It starts a local fixture and the real Memory Hub API, captures through the installed CLI and API preview/save endpoints in development mode, shuts down the fixture, and confirms that normal API and CLI search can still find the saved snapshot.
