"""Small browser and JSON API for searching local memories."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from memory_hub.store import MemoryStore

_PAGE = r'''<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Memory Hub Search</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
form, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
form { display: grid; grid-template-columns: repeat(auto-fit, minmax(135px, 1fr)); gap: .7rem; }
label { font-size: .85rem; }
input { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; }
button { padding: .6rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
.muted { color: #65717e; font-size: .9rem; }
.meta { display: flex; gap: .4rem; flex-wrap: wrap; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
mark { background: #ffdf74; }
.neighbor { border-left: 3px solid #d1d8df; padding: .4rem .7rem; margin: .4rem 0; }
a { color: #145fc0; }
pre { white-space: pre-wrap; font: inherit; }
textarea { display: block; width: 100%; box-sizing: border-box; min-height: 4rem; margin: .2rem 0 .7rem; }
</style>
<body>
<h1>Memory Hub</h1>
<p class="muted">Search notes and inbox records, with their timeline and source context.</p>
<form id="search">
  <label>Phrase or keywords<input name="q" autofocus></label>
  <label>Tag<input name="tag"></label>
  <label>Person<input name="person"></label>
  <label>Project<input name="project"></label>
  <label>From<input name="after" type="date"></label>
  <label>Through<input name="before" type="date"></label>
  <button>Search timeline</button>
</form>
<div id="status" class="muted"></div>
<main id="results"></main>
<script>
const form = document.querySelector('#search');
const results = document.querySelector('#results');
const status = document.querySelector('#status');

function addHighlightedText(target, value, terms = []) {
  const content = String(value || '');
  const lower = content.toLocaleLowerCase();
  const hits = [];
  for (const term of terms) {
    const start = lower.indexOf(term.toLocaleLowerCase());
    if (start >= 0) hits.push([start, start + term.length]);
  }
  hits.sort((left, right) => left[0] - right[0]);
  let cursor = 0;
  for (const [start, end] of hits) {
    if (start < cursor) continue;
    target.append(document.createTextNode(content.slice(cursor, start)));
    const mark = document.createElement('mark');
    mark.textContent = content.slice(start, end);
    target.append(mark);
    cursor = end;
  }
  target.append(document.createTextNode(content.slice(cursor)));
}

function linkedFilter(label, value, parameter) {
  const link = document.createElement('a');
  link.className = 'pill';
  link.href = '/?' + new URLSearchParams({ [parameter]: value });
  link.textContent = `${label}: ${value}`;
  return link;
}

function profileLink(label, value, kind) {
  const link = document.createElement('a');
  link.className = 'pill';
  link.href = `/profiles/${kind}/${encodeURIComponent(value)}`;
  link.textContent = `${label} profile`;
  return link;
}

function card(item, terms = [], isNeighbor = false) {
  const article = document.createElement('article');
  article.className = isNeighbor ? 'neighbor' : 'card';
  const heading = document.createElement(isNeighbor ? 'strong' : 'h2');
  heading.textContent = item.title || `${item.record_type === 'inbox' ? 'Inbox item' : 'Memory'} #${item.id}`;
  article.append(heading);

  const date = document.createElement('div');
  date.className = 'muted';
  date.textContent = item.created_at;
  article.append(date);

  const excerpt = document.createElement(isNeighbor ? 'div' : 'p');
  addHighlightedText(excerpt, item.snippet, isNeighbor ? [] : terms);
  article.append(excerpt);
  if (isNeighbor) return article;

  const metadata = document.createElement('div');
  metadata.className = 'meta';
  for (const tag of item.tags || []) {
    const label = document.createElement('span');
    label.className = 'pill';
    label.textContent = `#${tag}`;
    metadata.append(label);
  }
  for (const person of item.people || []) {
    metadata.append(linkedFilter('Person', person, 'person'));
    metadata.append(profileLink('Person', person, 'person'));
  }
  const linkedProjects = item.projects || (item.project ? [item.project] : []);
  for (const project of linkedProjects) {
    metadata.append(linkedFilter('Project', project, 'project'));
    metadata.append(profileLink('Project', project, 'project'));
  }
  const recordType = document.createElement('span');
  recordType.className = 'pill';
  recordType.textContent = item.record_type;
  metadata.append(recordType);
  article.append(metadata);

  const actions = document.createElement('p');
  const sourceLink = document.createElement('a');
  sourceLink.href = item.source_action.href;
  sourceLink.textContent = 'Open source record';
  actions.append(sourceLink);
  if (item.source_url && /^https?:\/\//i.test(item.source_url)) {
    const originalLink = document.createElement('a');
    originalLink.href = item.source_url;
    originalLink.rel = 'noreferrer';
    originalLink.textContent = ' · Open original source';
    actions.append(originalLink);
  }
  article.append(actions);

  if (item.neighbors?.length) {
    const nearbyLabel = document.createElement('p');
    nearbyLabel.className = 'muted';
    nearbyLabel.textContent = 'Nearby events';
    article.append(nearbyLabel);
    for (const event of item.neighbors) article.append(card(event, [], true));
  }
  return article;
}

async function search(event) {
  event?.preventDefault();
  const parameters = new URLSearchParams(new FormData(form));
  for (const [key, value] of [...parameters]) if (!value) parameters.delete(key);
  results.replaceChildren();
  status.textContent = 'Searching…';
  try {
    const response = await fetch('/api/timeline?' + parameters);
    const timeline = await response.json();
    if (!response.ok) throw Error(timeline.error || 'Search failed');
    if (!timeline.groups.length) {
      status.textContent = 'No memories found.';
      return;
    }
    status.textContent = `${timeline.count} result${timeline.count === 1 ? '' : 's'} across ${timeline.groups.length} dates`;
    const terms = (parameters.get('q') || '').match(/[\p{L}\p{N}]+/gu) || [];
    for (const group of timeline.groups) {
      const section = document.createElement('section');
      const heading = document.createElement('h2');
      heading.textContent = group.date;
      section.append(heading);
      for (const item of group.results) section.append(card(item, terms));
      results.append(section);
    }
  } catch (error) {
    status.textContent = error.message;
  }
}

form.addEventListener('submit', search);
const initial = new URLSearchParams(location.search);
for (const [key, value] of initial) {
  const field = form.elements.namedItem(key);
  if (field) field.value = value;
}

const recordMatch = location.pathname.match(/^\/records\/(\d+)$/);
const profileMatch = location.pathname.match(/^\/profiles\/(person|project)\/(.+)$/);
if (profileMatch) {
  const kind = profileMatch[1];
  const name = decodeURIComponent(profileMatch[2]);
  form.remove();
  fetch('/api/profiles?' + new URLSearchParams({ name, kind }))
    .then(async response => {
      const profile = await response.json();
      if (!response.ok) throw Error(profile.error || 'Profile not found');
      status.textContent = `${profile.kind} profile`;
      const heading = document.createElement('h1');
      heading.textContent = profile.name;
      results.append(heading);
      if (profile.aliases?.length) {
        const aliases = document.createElement('p');
        aliases.className = 'muted';
        aliases.textContent = `Also known as ${profile.aliases.join(', ')}`;
        results.append(aliases);
      }
      if (profile.summary) {
        const summary = document.createElement('p');
        summary.textContent = profile.summary;
        results.append(summary);
      }
      const tags = document.createElement('p');
      tags.className = 'meta';
      for (const value of profile.tags || []) {
        const tag = document.createElement('span');
        tag.className = 'pill';
        tag.textContent = `#${value}`;
        tags.append(tag);
      }
      results.append(tags);
      const related = [...(profile.related_people || []).map(value => `Person: ${value}`),
                       ...(profile.related_projects || []).map(value => `Project: ${value}`)];
      if (related.length) {
        const context = document.createElement('p');
        context.className = 'muted';
        context.textContent = related.join(' · ');
        results.append(context);
      }
      const timeline = document.createElement('section');
      const timelineHeading = document.createElement('h2');
      timelineHeading.textContent = 'Timeline';
      timeline.append(timelineHeading);
      for (const memory of profile.facts || profile.memories || []) {
        const article = document.createElement('article');
        const title = document.createElement('h3');
        title.textContent = memory.title || `Memory #${memory.id}`;
        const date = document.createElement('div');
        date.className = 'muted';
        date.textContent = memory.created_at;
        const content = document.createElement('pre');
        content.textContent = memory.content;
        article.append(title, date, content);
        if (memory.pinned) {
          const pinned = document.createElement('span');
          pinned.className = 'pill';
          pinned.textContent = 'Pinned fact';
          article.append(pinned);
        }
        for (const tagName of memory.tags || []) {
          const tag = document.createElement('span');
          tag.className = 'pill';
          tag.textContent = `#${tagName}`;
          article.append(tag);
        }
        const source = memory.source_ref;
        if (source?.href) {
          const link = document.createElement('a');
          link.href = source.href;
          link.textContent = source.label || 'Open source record';
          article.append(document.createTextNode(' '), link);
        }
        if (memory.source_url && /^https?:\/\//i.test(memory.source_url)) {
          const link = document.createElement('a');
          link.href = memory.source_url;
          link.rel = 'noreferrer';
          link.textContent = 'Open original source';
          article.append(document.createTextNode(' · '), link);
        }
        timeline.append(article);
      }
      results.append(timeline);

      const edit = document.createElement('details');
      const summaryLabel = document.createElement('summary');
      summaryLabel.textContent = 'Correct profile details';
      const editForm = document.createElement('form');
      editForm.innerHTML = '<label>Display name<input name="display_name"></label>' +
        '<label>Summary<textarea name="summary"></textarea></label>' +
        '<label>Aliases, comma-separated<input name="aliases"></label>' +
        '<label>Pinned memory IDs, comma-separated<input name="pinned"></label>' +
        '<label>Hidden memory IDs, comma-separated<input name="hidden"></label>' +
        '<button>Save profile details</button>';
      editForm.elements.display_name.value = profile.corrections?.name || '';
      editForm.elements.summary.value = profile.corrections?.summary || '';
      editForm.elements.aliases.value = (profile.aliases || []).join(', ');
      editForm.elements.pinned.value = (profile.pinned_memory_ids || []).join(', ');
      editForm.elements.hidden.value = (profile.hidden_memory_ids || []).join(', ');
      editForm.addEventListener('submit', async event => {
        event.preventDefault();
        const corrections = {
          name: editForm.elements.display_name.value.trim() || null,
          summary: editForm.elements.summary.value.trim() || null,
        };
        const list = name => editForm.elements[name].value.split(',').map(value => value.trim()).filter(Boolean);
        try {
          const saved = await fetch('/api/profiles', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              name, kind,
              aliases: list('aliases'),
              pinned: list('pinned').map(Number),
              hidden: list('hidden').map(Number),
              corrections,
            }),
          });
          const payload = await saved.json();
          if (!saved.ok) throw Error(payload.error || 'Could not save profile');
          location.reload();
        } catch (error) {
          status.textContent = error.message;
        }
      });
      edit.append(summaryLabel, editForm);
      results.append(edit);
      const exportLink = document.createElement('a');
      exportLink.href = '/api/profiles/export?' + new URLSearchParams({ name, kind, format: 'markdown' });
      exportLink.textContent = 'Download Markdown briefing';
      results.append(exportLink);
    })
    .catch(error => { status.textContent = error.message; });
} else if (recordMatch) {
  fetch('/api/records/' + recordMatch[1])
    .then(response => response.json())
    .then(record => {
      form.remove();
      if (record.error) {
        status.textContent = record.error;
        return;
      }
      status.textContent = 'Source record';
      const article = document.createElement('article');
      const heading = document.createElement('h2');
      heading.textContent = record.title || `Memory #${record.id}`;
      const metadata = document.createElement('p');
      metadata.className = 'muted';
      metadata.textContent = [
        record.created_at,
        record.record_type,
        ...(record.projects || (record.project ? [record.project] : [])).map(project => `Project: ${project}`),
        ...(record.people || []).map(person => `Person: ${person}`),
      ].filter(Boolean).join(' · ');
      const content = document.createElement('pre');
      content.textContent = record.content;
      article.append(heading, metadata, content);
      results.append(article);
      const back = document.createElement('a');
      back.href = '/';
      back.textContent = '← Back to search';
      results.append(back);
    })
    .catch(() => { status.textContent = 'Could not load record'; });
} else {
  search();
}
</script>
</body>
</html>'''


def create_handler(store: MemoryStore, profile_store: object | None = None) -> type[BaseHTTPRequestHandler]:
    """Bind the local HTTP routes to a store."""
    if profile_store is None:
        from memory_hub.profiles import ProfileStore

        profile_store = ProfileStore(store.db_path)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, body: str, content_type: str) -> None:
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status: int, value: object) -> None:
            self._send(status, json.dumps(value, ensure_ascii=False), "application/json; charset=utf-8")

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if (parsed.path == "/" or (parsed.path.startswith("/records/") and parsed.path[9:].isdigit())
                    or parsed.path.startswith("/profiles/")):
                self._send(200, _PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/api/profiles":
                values = parse_qs(parsed.query)
                name = values.get("name", [""])[0]
                kind = values.get("kind", [None])[0]
                if not name:
                    self._json(400, {"error": "profile name is required"})
                    return
                try:
                    profile = profile_store.get(name, kind)
                    self._json(200 if profile is not None else 404,
                               profile if profile is not None else {"error": "Profile not found"})
                except ValueError as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/profiles/export":
                values = parse_qs(parsed.query)
                name = values.get("name", [""])[0]
                kind = values.get("kind", [None])[0]
                output_format = values.get("format", ["markdown"])[0]
                if not name:
                    self._json(400, {"error": "profile name is required"})
                    return
                try:
                    output = profile_store.export(name, kind, format=output_format)
                    if output is None:
                        self._json(404, {"error": "Profile not found"})
                    elif output_format == "json":
                        self._json(200, output)
                    else:
                        self._send(200, str(output), "text/markdown; charset=utf-8")
                except ValueError as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path in {"/api/search", "/api/timeline"}:
                values = parse_qs(parsed.query)
                query = values.get("q", values.get("query", [""]))[0]
                try:
                    options = {
                        "limit": int(values.get("limit", ["20"])[0]),
                        "tags": values.get("tag", []),
                        "after": values.get("after", [None])[0],
                        "before": values.get("before", [None])[0],
                        "person": values.get("person", [None])[0],
                        "project": values.get("project", [None])[0],
                    }
                    if parsed.path == "/api/timeline" or values.get("timeline") == ["1"]:
                        self._json(200, store.search_timeline(query, **options))
                    else:
                        self._json(200, {"query": query, "results": store.search(query, **options)})
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path.startswith("/api/records/"):
                record = store.get(parsed.path.removeprefix("/api/records/"))
                self._json(200 if record is not None else 404, record or {"error": "Record not found"})
                return
            self._json(404, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path != "/api/profiles":
                self._json(404, {"error": "Not found"})
                return
            try:
                payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                if not isinstance(payload, dict):
                    self._json(400, {"error": "request body must be a JSON object"})
                    return
                name = str(payload.get("name", "")).strip()
                if not name:
                    self._json(400, {"error": "profile name is required"})
                    return
                updates = {
                    key: payload[key]
                    for key in ("aliases", "pinned", "hidden", "corrections")
                    if key in payload
                }
                profile = profile_store.update(name, payload.get("kind"), **updates)
                self._json(200 if profile is not None else 404,
                           profile if profile is not None else {"error": "Profile not found"})
            except (json.JSONDecodeError, TypeError, ValueError) as error:
                self._json(400, {"error": str(error) or "invalid JSON body"})

        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler


def run_server(db_path: str, host: str = "127.0.0.1", port: int = 8765) -> None:
    """Serve the search UI and API on localhost."""
    from memory_hub.profiles import ProfileStore

    store = MemoryStore(db_path)
    profiles = ProfileStore(db_path)
    server = HTTPServer((host, port), create_handler(store, profiles))
    print(f"Memory Hub search: http://{host}:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        profiles.close()
        store.close()
