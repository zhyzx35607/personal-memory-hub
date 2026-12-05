"""Small browser and JSON API for searching local memories."""

from __future__ import annotations

import json
import sqlite3
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from memory_hub.context_packs import ContextPackStore
from memory_hub.inbox import InboxStore
from memory_hub.people import PeopleStore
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
input, textarea, select { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
textarea { min-height: 5rem; }
button { padding: .6rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
.secondary { background: #526171; }
.pack-layout { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 1rem; }
.pack-controls, .pack-preview, .pack-memory { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
.pack-memory { display: flex; align-items: start; gap: .6rem; }
.pack-memory input { width: auto; margin: .25rem 0; }
.pack-memory label { flex: 1; }
.pack-memory button { padding: .35rem .55rem; }
.pack-section { margin: .7rem 0; }
.pack-section label { display: block; font-weight: 600; }
.pack-actions { display: flex; gap: .5rem; flex-wrap: wrap; margin: .7rem 0; }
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
<p><a href="/capture">Capture page</a> · <a href="/timeline">Timeline</a> · <a href="/people">People</a> · <a href="/inbox">Inbox</a></p>
<p class="muted">Search notes and inbox records, with their timeline and source context.</p>
<section class="pack-controls" aria-labelledby="packs-title">
  <h2 id="packs-title">Context packs</h2>
  <p class="muted">Select and order memories, edit the briefing sections, then preview and export the saved Markdown.</p>
  <div class="pack-layout">
    <div>
      <label>Find memories<input id="pack-search" placeholder="Project name or keywords"></label>
      <div class="pack-actions"><button id="pack-search-button" type="button">Search memories</button></div>
      <div id="pack-search-results"></div>
      <h3>Included memories</h3>
      <div id="pack-selected"></div>
    </div>
    <div>
      <label>Saved pack<select id="pack-saved"><option value="">Choose a saved pack…</option></select></label>
      <div class="pack-actions"><button id="pack-open" class="secondary" type="button">Open</button></div>
      <label>Pack name<input id="pack-name" placeholder="Project launch"></label>
      <label>Output length target (words)<input id="pack-target" type="number" min="50" max="10000" step="50" value="500"></label>
      <div class="pack-section"><label for="pack-background">Project background</label><textarea id="pack-background"></textarea></div>
      <div class="pack-section"><label for="pack-decisions">Decisions</label><textarea id="pack-decisions"></textarea></div>
      <div class="pack-section"><label for="pack-constraints">Constraints</label><textarea id="pack-constraints"></textarea></div>
      <div class="pack-section"><label for="pack-open-questions">Open questions</label><textarea id="pack-open-questions"></textarea></div>
      <div class="pack-actions">
        <button id="pack-new" class="secondary" type="button">New pack</button>
        <button id="pack-preview-button" type="button">Preview</button>
        <button id="pack-save-button" type="button">Save pack</button>
        <button id="pack-copy" class="secondary" type="button">Copy</button>
        <button id="pack-download" class="secondary" type="button">Download Markdown</button>
      </div>
    </div>
  </div>
  <div id="pack-status" class="muted" aria-live="polite"></div>
  <article class="pack-preview"><h3>Exact Markdown preview</h3><pre id="pack-markdown"></pre></article>
</section>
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
    const page = document.createElement('a');
    page.className = 'pill';
    page.href = '/people?' + new URLSearchParams({ name: person });
    page.textContent = 'People page';
    metadata.append(page);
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
  parameters.set('timeline', '1');
  results.replaceChildren();
  status.textContent = 'Searching…';
  try {
    const response = await fetch('/api/search?' + parameters);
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
        record.occurrence_date ? `Happened ${record.occurrence_date}` : '',
        record.record_type,
        ...(record.projects || (record.project ? [record.project] : [])).map(project => `Project: ${project}`),
        ...(record.people || []).map(person => `Person: ${person}`),
      ].filter(Boolean).join(' · ');
      const content = document.createElement('pre');
      content.textContent = record.content;
      article.append(heading, metadata, content);
      results.append(article);
      const occurrenceForm = document.createElement('form');
      occurrenceForm.innerHTML = '<label>When it happened (optional)<input name="occurrence_date" type="date"></label>' +
        '<button>Save event date</button><span class="muted">Capture time stays unchanged.</span>';
      occurrenceForm.elements.occurrence_date.value = record.occurrence_date || '';
      occurrenceForm.addEventListener('submit', async event => {
        event.preventDefault();
        try {
          const response = await fetch(`/api/records/${record.id}/occurrence-date`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ occurrence_date: occurrenceForm.elements.occurrence_date.value || null }),
          });
          const updated = await response.json();
          if (!response.ok) throw Error(updated.error || 'Could not save event date');
          const occurrence = updated.occurrence_date ? `Happened ${updated.occurrence_date}` : '';
          metadata.textContent = [
            updated.created_at,
            occurrence,
            updated.record_type,
            ...(updated.projects || (updated.project ? [updated.project] : [])).map(project => `Project: ${project}`),
            ...(updated.people || []).map(person => `Person: ${person}`),
          ].filter(Boolean).join(' · ');
          status.textContent = updated.occurrence_date ? 'Event date saved.' : 'Event date cleared.';
        } catch (error) {
          status.textContent = error.message;
        }
      });
      results.append(occurrenceForm);
      const back = document.createElement('a');
      back.href = '/';
      back.textContent = '← Back to search';
      results.append(back);
    })
    .catch(() => { status.textContent = 'Could not load record'; });
} else {
  search();
}

const packSearch = document.querySelector('#pack-search');
const packSearchResults = document.querySelector('#pack-search-results');
const packSelected = document.querySelector('#pack-selected');
const packSaved = document.querySelector('#pack-saved');
const packName = document.querySelector('#pack-name');
const packTarget = document.querySelector('#pack-target');
const packMarkdown = document.querySelector('#pack-markdown');
const packStatus = document.querySelector('#pack-status');
const sectionFields = {
  background: document.querySelector('#pack-background'),
  decisions: document.querySelector('#pack-decisions'),
  constraints: document.querySelector('#pack-constraints'),
  open_questions: document.querySelector('#pack-open-questions'),
};
let selectedMemories = [];
let foundMemories = [];
let activePackId = null;

async function packRequest(path, options = {}) {
  const response = await fetch(path, options);
  const type = response.headers.get('content-type') || '';
  const value = type.includes('json') ? await response.json() : await response.text();
  if (!response.ok) throw Error((value && value.error) || value || 'Context pack request failed');
  return value;
}

function memoryLinks(record) {
  const links = [document.createElement('a')];
  links[0].href = `/records/${record.id}`;
  links[0].textContent = 'Open memory';
  if (record.source_url && /^https?:\/\//i.test(record.source_url)) {
    const original = document.createElement('a');
    original.href = record.source_url;
    original.rel = 'noreferrer';
    original.textContent = 'Original source';
    links.push(original);
  }
  return links;
}

function renderPackMemories() {
  packSelected.replaceChildren();
  selectedMemories.forEach((memory, index) => {
    const row = document.createElement('div');
    row.className = 'pack-memory';
    const label = document.createElement('label');
    label.textContent = `${memory.title || `Memory #${memory.id}`} — ${(memory.content || memory.snippet || '').slice(0, 180)}`;
    const links = document.createElement('span');
    for (const link of memoryLinks(memory)) {
      if (links.childNodes.length) links.append(document.createTextNode(' · '));
      links.append(link);
    }
    const move = (offset) => {
      [selectedMemories[index], selectedMemories[index + offset]] = [selectedMemories[index + offset], selectedMemories[index]];
      renderPackMemories(); renderPackSearchResults();
    };
    const up = document.createElement('button');
    up.type = 'button'; up.className = 'secondary'; up.textContent = '↑'; up.title = 'Move up';
    up.disabled = index === 0; up.addEventListener('click', () => move(-1));
    const down = document.createElement('button');
    down.type = 'button'; down.className = 'secondary'; down.textContent = '↓'; down.title = 'Move down';
    down.disabled = index === selectedMemories.length - 1; down.addEventListener('click', () => move(1));
    const remove = document.createElement('button');
    remove.type = 'button'; remove.className = 'secondary'; remove.textContent = 'Remove';
    remove.addEventListener('click', () => {
      selectedMemories.splice(index, 1); renderPackMemories(); renderPackSearchResults();
    });
    row.append(label, links, up, down, remove);
    packSelected.append(row);
  });
}

function renderPackSearchResults() {
  packSearchResults.replaceChildren();
  for (const record of foundMemories) {
    const row = document.createElement('div');
    row.className = 'pack-memory';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.checked = selectedMemories.some(memory => Number(memory.id) === Number(record.id));
    checkbox.setAttribute('aria-label', `Include memory ${record.title || record.id}`);
    checkbox.addEventListener('change', () => {
      const index = selectedMemories.findIndex(memory => Number(memory.id) === Number(record.id));
      if (checkbox.checked && index < 0) selectedMemories.push(record);
      if (!checkbox.checked && index >= 0) selectedMemories.splice(index, 1);
      renderPackMemories(); renderPackSearchResults();
    });
    const label = document.createElement('label');
    label.textContent = `${record.title || `Memory #${record.id}`} — ${record.snippet || record.content || ''}`;
    row.append(checkbox, label, ...memoryLinks(record));
    packSearchResults.append(row);
  }
}

async function searchPackMemories() {
  const query = packSearch.value.trim();
  if (!query) { packStatus.textContent = 'Enter a phrase or keywords to search memories.'; return; }
  packSearchResults.replaceChildren();
  packStatus.textContent = 'Searching memories…';
  try {
    const result = await packRequest('/api/search?' + new URLSearchParams({ q: query, limit: '50' }));
    foundMemories = result.results || [];
    renderPackSearchResults();
    packStatus.textContent = `${foundMemories.length} memories found. Select any to include them in order.`;
  } catch (error) { packStatus.textContent = error.message; }
}

function currentDraft() {
  return {
    name: packName.value.trim(),
    memory_ids: selectedMemories.map(memory => memory.id),
    memories: selectedMemories,
    sections: Object.fromEntries(Object.entries(sectionFields).map(([key, field]) => [key, field.value])),
    word_target: Number(packTarget.value) || 500,
  };
}

function fillPack(pack) {
  activePackId = pack.id;
  packName.value = pack.name || '';
  packTarget.value = pack.word_target || 500;
  for (const [key, field] of Object.entries(sectionFields)) field.value = (pack.sections && pack.sections[key]) || '';
  const memoriesById = new Map((pack.memories || []).map(memory => [Number(memory.id), memory]));
  selectedMemories = (pack.memory_ids || []).map(id => memoriesById.get(Number(id))).filter(Boolean);
  renderPackMemories(); renderPackSearchResults();
  packMarkdown.textContent = pack.markdown || '';
  packStatus.textContent = `Opened “${pack.name}”.`;
}

async function refreshPacks(selectedId = null) {
  try {
    const packs = await packRequest('/api/context-packs');
    packSaved.replaceChildren(new Option('Choose a saved pack…', ''));
    for (const pack of packs) packSaved.add(new Option(pack.name, pack.id));
    if (selectedId !== null) packSaved.value = String(selectedId);
  } catch (error) { packStatus.textContent = error.message; }
}

document.querySelector('#pack-search-button').addEventListener('click', searchPackMemories);
packSearch.addEventListener('keydown', event => {
  if (event.key === 'Enter') { event.preventDefault(); searchPackMemories(); }
});
document.querySelector('#pack-open').addEventListener('click', async () => {
  if (!packSaved.value) return;
  try { fillPack(await packRequest(`/api/context-packs/${encodeURIComponent(packSaved.value)}`)); }
  catch (error) { packStatus.textContent = error.message; }
});
document.querySelector('#pack-new').addEventListener('click', () => {
  activePackId = null; selectedMemories = []; packSaved.value = ''; packName.value = '';
  packTarget.value = 500; packMarkdown.textContent = '';
  for (const field of Object.values(sectionFields)) field.value = '';
  renderPackMemories(); renderPackSearchResults();
  packStatus.textContent = 'Ready to build a new context pack.';
});
document.querySelector('#pack-preview-button').addEventListener('click', async () => {
  try {
    const preview = await packRequest('/api/context-packs/preview', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(currentDraft()),
    });
    packMarkdown.textContent = preview.markdown;
    packStatus.textContent = 'Preview updated from the current edits.';
  } catch (error) { packStatus.textContent = error.message; }
});
document.querySelector('#pack-save-button').addEventListener('click', async () => {
  try {
    const draft = currentDraft();
    if (activePackId !== null) draft.pack_id = activePackId;
    const pack = await packRequest('/api/context-packs', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(draft),
    });
    fillPack(pack);
    await refreshPacks(pack.id);
    packStatus.textContent = `Saved “${pack.name}”; preview is the exact exported Markdown.`;
  } catch (error) { packStatus.textContent = error.message; }
});
document.querySelector('#pack-copy').addEventListener('click', async () => {
  try {
    if (!packMarkdown.textContent) throw Error('Preview or save this pack first.');
    await navigator.clipboard.writeText(packMarkdown.textContent);
    packStatus.textContent = 'Markdown copied to the clipboard.';
  } catch (error) { packStatus.textContent = error.message; }
});
document.querySelector('#pack-download').addEventListener('click', () => {
  if (!packMarkdown.textContent) { packStatus.textContent = 'Preview or save this pack first.'; return; }
  const blob = new Blob([packMarkdown.textContent], { type: 'text/markdown;charset=utf-8' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  const filename = (packName.value.trim() || 'context-pack').replace(/[^\w-]+/g, '-').replace(/^-|-$/g, '');
  link.download = `${filename || 'context-pack'}.md`;
  link.click(); URL.revokeObjectURL(link.href);
});
refreshPacks();
</script>
</body>
</html>'''


_CAPTURE_PAGE = r'''<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Capture page · Memory Hub</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
form, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
label { display: block; margin: .7rem 0; }
input, textarea { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
textarea { min-height: 5rem; }
button { padding: .6rem .8rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; margin-right: .4rem; }
button:disabled { opacity: .55; cursor: default; }
.secondary { background: #526171; }
.muted { color: #65717e; font-size: .9rem; }
a { color: #145fc0; }
pre { white-space: pre-wrap; font: inherit; }
</style>
<body>
<h1>Capture a web page</h1>
<p><a href="/">Search memories</a> · <a href="/timeline">Timeline</a> · <a href="/inbox">Inbox</a></p>
<p class="muted">Fetch a public article, review its readable text, then save a searchable snapshot. This does not access sign-ins, bypass paywalls, or read browser profiles.</p>
<form id="capture-form">
  <label>Public page URL<input name="url" type="url" placeholder="https://example.com/article" required></label>
  <label>Your note<textarea name="note" placeholder="Why this is useful to you"></textarea></label>
  <label>Tags, comma separated<input name="tags" placeholder="reading, research"></label>
  <div><button id="preview-button">Preview page</button><button id="save-button" type="button" disabled>Save snapshot</button></div>
</form>
<div id="capture-status" class="muted" aria-live="polite"></div>
<article id="capture-preview" hidden>
  <h2>Snapshot preview</h2>
  <h3 id="preview-title"></h3>
  <div class="muted" id="preview-metadata"></div>
  <pre id="preview-text"></pre>
</article>
<script>
const form = document.querySelector('#capture-form');
const status = document.querySelector('#capture-status');
const preview = document.querySelector('#capture-preview');
const previewTitle = document.querySelector('#preview-title');
const previewMetadata = document.querySelector('#preview-metadata');
const previewText = document.querySelector('#preview-text');
const saveButton = document.querySelector('#save-button');
let hasPreview = false;

async function post(path, value) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(value),
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error || 'Capture failed');
  return result;
}

form.addEventListener('submit', async event => {
  event.preventDefault();
  hasPreview = false;
  saveButton.disabled = true;
  preview.hidden = true;
  status.textContent = 'Fetching page…';
  try {
    const values = new FormData(form);
    const page = await post('/api/capture-url/preview', { url: values.get('url') });
    previewTitle.textContent = page.title;
    previewMetadata.textContent = `${page.source_url} · captured ${page.captured_at}`;
    previewText.textContent = page.text;
    preview.hidden = false;
    hasPreview = true;
    saveButton.disabled = false;
    status.textContent = 'Review this snapshot, note, and tags before saving.';
  } catch (error) {
    status.textContent = error.message;
  }
});

form.elements.url.addEventListener('input', () => {
  hasPreview = false;
  saveButton.disabled = true;
  preview.hidden = true;
});

saveButton.addEventListener('click', async () => {
  if (!hasPreview) return;
  saveButton.disabled = true;
  status.textContent = 'Saving snapshot…';
  try {
    const values = new FormData(form);
    const memory = await post('/api/capture-url', {
      url: values.get('url'),
      note: values.get('note'),
      tags: String(values.get('tags') || '').split(',').map(tag => tag.trim()).filter(Boolean),
    });
    status.textContent = `Saved snapshot as memory #${memory.id}. `;
    const link = document.createElement('a');
    link.href = `/records/${memory.id}`;
    link.textContent = 'Open saved memory';
    status.append(link);
  } catch (error) {
    status.textContent = error.message;
    saveButton.disabled = false;
  }
});
</script>
</body>
</html>'''


_TIMELINE_PAGE = r'''<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Timeline · Memory Hub</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
form, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
form { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: .7rem; }
label { font-size: .9rem; }
input, select { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
button { padding: .6rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; align-self: end; }
.muted { color: #65717e; font-size: .9rem; }
.meta { display: flex; gap: .4rem; flex-wrap: wrap; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
.month { border-left: 3px solid #dce1e6; margin: 1.5rem 0; padding-left: 1rem; }
a { color: #145fc0; }
pre { white-space: pre-wrap; font: inherit; margin-bottom: 0; }
</style>
<body>
<h1>Memory timeline</h1>
<p><a href="/">Search</a> · <a href="/capture">Capture page</a> · <a href="/people">People</a> · <a href="/inbox">Inbox</a></p>
<p class="muted">Browse memories by capture date or the date the event happened. Memories without an occurrence date appear in the capture-date timeline.</p>
<form id="timeline-filters">
  <label>Text<input name="q" placeholder="Search memories"></label>
  <label>Tag<input name="tag" placeholder="travel"></label>
  <label>Date basis<select name="basis"><option value="occurrence">When it happened</option><option value="capture">When it was saved</option></select></label>
  <label>From<input name="after" type="date"></label>
  <label>Through<input name="before" type="date"></label>
  <button>Show timeline</button>
</form>
<div id="timeline-status" class="muted" aria-live="polite"></div>
<main id="timeline-results"></main>
<script>
const form = document.querySelector('#timeline-filters');
const status = document.querySelector('#timeline-status');
const results = document.querySelector('#timeline-results');

function appendEntry(group, item, groupDate) {
  const article = document.createElement('article');
  const heading = document.createElement('h3');
  heading.textContent = item.title || `Memory #${item.id}`;
  const timelineDate = document.createElement('div');
  timelineDate.className = 'muted';
  const effectiveDate = item.effective_date || groupDate;
  const dateLabel = item.timeline_date_source === 'occurrence' ? 'Event date' : 'Capture date';
  timelineDate.textContent = `${dateLabel} · ${effectiveDate}`;
  const savedDate = document.createElement('div');
  savedDate.className = 'muted';
  savedDate.textContent = `Saved ${item.created_at}`;
  const text = document.createElement('pre');
  text.textContent = item.snippet || item.content || '';
  const metadata = document.createElement('div');
  metadata.className = 'meta';
  for (const tag of item.tags || []) {
    const pill = document.createElement('span');
    pill.className = 'pill';
    pill.textContent = `#${tag}`;
    metadata.append(pill);
  }
  const open = document.createElement('a');
  open.href = `/records/${item.id}`;
  open.textContent = 'Open memory';
  article.append(heading, timelineDate, savedDate, text, metadata, open);
  group.append(article);
}

async function loadTimeline(event) {
  event?.preventDefault();
  const parameters = new URLSearchParams(new FormData(form));
  for (const [key, value] of [...parameters]) if (!value) parameters.delete(key);
  results.replaceChildren();
  status.textContent = 'Loading timeline…';
  try {
    const response = await fetch('/api/timeline?' + parameters);
    const timeline = await response.json();
    if (!response.ok) throw Error(timeline.error || 'Could not load timeline');
    if (!timeline.groups.length) {
      status.textContent = 'No memories found for these filters.';
      return;
    }
    status.textContent = `${timeline.count} memor${timeline.count === 1 ? 'y' : 'ies'}`;
    let currentMonth = '';
    let monthSection = null;
    for (const group of timeline.groups) {
      const date = new Date(`${group.date}T00:00:00`);
      const month = Number.isNaN(date.valueOf()) ? group.date.slice(0, 7) :
        date.toLocaleDateString(undefined, { month: 'long', year: 'numeric' });
      if (month !== currentMonth) {
        currentMonth = month;
        monthSection = document.createElement('section');
        monthSection.className = 'month';
        const monthHeading = document.createElement('h2');
        monthHeading.textContent = month;
        monthSection.append(monthHeading);
        results.append(monthSection);
      }
      const dayHeading = document.createElement('h3');
      dayHeading.textContent = date.toLocaleDateString(undefined, {
        weekday: 'long', month: 'long', day: 'numeric', year: 'numeric',
      });
      monthSection.append(dayHeading);
      for (const item of group.results) appendEntry(monthSection, item, group.date);
    }
  } catch (error) {
    status.textContent = error.message;
  }
}

form.addEventListener('submit', loadTimeline);
for (const [key, value] of new URLSearchParams(location.search)) {
  const field = form.elements.namedItem(key);
  if (field) field.value = value;
}
loadTimeline();
</script>
</body>
</html>'''


_PEOPLE_PAGE = r'''<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>People · Memory Hub</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 920px; margin: 2rem auto; padding: 0 1rem; }
form, article, .panel { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
label { display: block; margin: .6rem 0; }
input, textarea { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
textarea { min-height: 4rem; }
button { padding: .5rem .7rem; margin: .2rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
.secondary { background: #526171; }
.muted { color: #65717e; font-size: .9rem; }
.pill { display: inline-block; background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; margin: .15rem; }
.source { margin-left: .4rem; }
.columns { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 1rem; }
.memory-result { display: flex; align-items: start; justify-content: space-between; gap: 1rem; }
.memory-result p { margin: .35rem 0; }
a { color: #145fc0; }
pre { white-space: pre-wrap; font: inherit; }
</style>
<body>
<h1><a href="/people">People</a></h1>
<p><a href="/">Search memories</a> · <a href="/capture">Capture page</a> · <a href="/inbox">Inbox</a></p>
<div id="status" class="muted" aria-live="polite"></div>
<main id="app"></main>
<script>
const app = document.querySelector('#app');
const status = document.querySelector('#status');
const pathPerson = location.pathname.match(/^\/people\/(\d+)$/);
const queryName = new URLSearchParams(location.search).get('name');

async function request(path, data) {
  const response = await fetch(path, {
    method: data ? 'POST' : 'GET',
    headers: data ? { 'Content-Type': 'application/json' } : {},
    body: data ? JSON.stringify(data) : undefined,
  });
  const value = await response.json();
  if (!response.ok) throw Error(value.error || 'Request failed');
  return value;
}

function aliasesFrom(value) {
  return value.split(',').map(alias => alias.trim()).filter(Boolean);
}

function sourceLink(record, label = 'Open source memory') {
  if (!record?.source_ref?.href) return null;
  const link = document.createElement('a');
  link.className = 'source'; link.href = record.source_ref.href; link.textContent = label;
  return link;
}

function section(title) {
  const area = document.createElement('section');
  const heading = document.createElement('h2'); heading.textContent = title; area.append(heading);
  return area;
}

async function loadList(query = '') {
  app.replaceChildren();
  const find = document.createElement('form');
  find.innerHTML = '<label>Find a person by name or alias<input name="query"></label><button>Find</button>';
  find.elements.query.value = query;
  find.addEventListener('submit', event => {
    event.preventDefault(); loadList(find.elements.query.value.trim());
  });
  app.append(find);

  const create = document.createElement('form');
  create.innerHTML = '<h2>Create a person</h2><label>Name<input name="name" required></label>' +
    '<label>Display name<input name="display_name"></label>' +
    '<label>Aliases<input name="aliases" placeholder="Nickname, alternate spelling"></label>' +
    '<button>Create page</button>';
  create.addEventListener('submit', async event => {
    event.preventDefault();
    try {
      const form = new FormData(create);
      const person = await request('/api/people', {
        name: form.get('name'), display_name: form.get('display_name'),
        aliases: aliasesFrom(String(form.get('aliases') || '')),
      });
      history.pushState({}, '', `/people/${person.id}`); await loadPerson(person.id);
    } catch (error) { status.textContent = error.message; }
  });
  app.append(create);

  try {
    const people = await request('/api/people' + (query ? '?' + new URLSearchParams({ q: query }) : ''));
    const list = section(query ? `Matches for “${query}”` : 'People');
    if (!people.length) {
      const empty = document.createElement('p'); empty.className = 'muted';
      empty.textContent = 'No people found.'; list.append(empty);
    }
    for (const person of people) {
      const item = document.createElement('article');
      const link = document.createElement('a'); link.href = `/people/${person.id}`;
      link.textContent = person.display_name;
      const canonical = document.createElement('div'); canonical.className = 'muted';
      canonical.textContent = person.display_name === person.name ? '' : person.name;
      const aliases = document.createElement('div'); aliases.className = 'muted';
      aliases.textContent = person.aliases.length ? `Also known as ${person.aliases.join(', ')}` : '';
      item.append(link, canonical, aliases); list.append(item);
    }
    app.append(list);
    status.textContent = `${people.length} ${people.length === 1 ? 'person' : 'people'}`;
  } catch (error) { status.textContent = error.message; }
}

async function loadPerson(identifier) {
  app.replaceChildren();
  try {
    const person = await request(`/api/people/${encodeURIComponent(identifier)}`);
    status.textContent = '';
    const title = document.createElement('h2'); title.textContent = person.display_name; app.append(title);
    if (person.display_name !== person.name) {
      const canonical = document.createElement('p'); canonical.className = 'muted';
      canonical.textContent = `Name: ${person.name}`; app.append(canonical);
    }
    if (person.aliases.length) {
      const aliases = document.createElement('p'); aliases.className = 'muted';
      aliases.textContent = `Also known as ${person.aliases.join(', ')}`; app.append(aliases);
    }

    const details = document.createElement('details');
    const summary = document.createElement('summary'); summary.textContent = 'Edit name and aliases';
    const edit = document.createElement('form');
    edit.innerHTML = '<label>Display name<input name="display_name"></label>' +
      '<label>Aliases<input name="aliases"></label><button>Save details</button>';
    edit.elements.display_name.value = person.display_name;
    edit.elements.aliases.value = person.aliases.join(', ');
    edit.addEventListener('submit', async event => {
      event.preventDefault();
      try {
        await request(`/api/people/${person.id}`, {
          display_name: edit.elements.display_name.value,
          aliases: aliasesFrom(edit.elements.aliases.value),
        });
        await loadPerson(person.id);
      } catch (error) { status.textContent = error.message; }
    });
    details.append(summary, edit); app.append(details);

    const columns = document.createElement('div'); columns.className = 'columns';
    const pinned = section('Pinned notes');
    if (!person.pinned_notes.length) {
      const empty = document.createElement('p'); empty.className = 'muted';
      empty.textContent = 'No pinned notes.'; pinned.append(empty);
    }
    for (const note of person.pinned_notes) {
      const card = document.createElement('article');
      const text = document.createElement('pre'); text.textContent = note.content; card.append(text);
      const source = sourceLink(note); if (source) card.append(source);
      const editLink = document.createElement('a');
      editLink.className = 'source'; editLink.href = `#conversation-${note.id}`;
      editLink.textContent = 'Edit note'; card.append(editLink);
      pinned.append(card);
    }
    columns.append(pinned);

    const noteForm = document.createElement('form');
    noteForm.innerHTML = '<h2>Add a meeting note</h2><label>What happened<textarea name="content" required></textarea></label>' +
      '<label>Link existing memory IDs<input name="memory_ids" placeholder="12, 18"></label>' +
      '<label><input type="checkbox" name="pinned"> Pin this note</label><button>Save meeting note</button>';
    noteForm.addEventListener('submit', async event => {
      event.preventDefault();
      try {
        const form = new FormData(noteForm);
        const memoryIds = String(form.get('memory_ids') || '').split(',').map(value => value.trim()).filter(Boolean).map(Number);
        await request(`/api/people/${person.id}/notes`, {
          content: form.get('content'), memory_ids: memoryIds, pinned: form.has('pinned'),
        });
        await loadPerson(person.id);
      } catch (error) { status.textContent = error.message; }
    });
    columns.append(noteForm); app.append(columns);

    const linked = section('Linked memories');
    const linkForm = document.createElement('form');
    linkForm.innerHTML = '<label>Find an existing memory<input name="query" required placeholder="Search a topic or phrase"></label><button>Search memories</button>';
    const memoryResults = document.createElement('div');
    linkForm.addEventListener('submit', async event => {
      event.preventDefault();
      try {
        const query = linkForm.elements.query.value.trim();
        if (!query) return;
        const found = await request('/api/search?' + new URLSearchParams({ q: query, limit: '30' }));
        memoryResults.replaceChildren();
        const linkedIds = new Set(person.linked_memories.map(memory => Number(memory.id)));
        for (const memory of found.results || []) {
          const card = document.createElement('article');
          card.className = 'memory-result';
          const details = document.createElement('div');
          const heading = document.createElement('h3');
          heading.textContent = memory.title || `Memory #${memory.id}`;
          const excerpt = document.createElement('p');
          excerpt.textContent = memory.snippet || '';
          const source = document.createElement('a');
          source.href = `/records/${memory.id}`;
          source.textContent = 'Open memory';
          details.append(heading, excerpt, source);
          const add = document.createElement('button');
          add.type = 'button';
          add.textContent = linkedIds.has(Number(memory.id)) ? 'Linked' : 'Link memory';
          add.disabled = linkedIds.has(Number(memory.id));
          add.addEventListener('click', async () => {
            try {
              await request(`/api/people/${person.id}/link`, { memory_id: Number(memory.id) });
              await loadPerson(person.id);
            } catch (error) { status.textContent = error.message; }
          });
          card.append(details, add);
          memoryResults.append(card);
        }
        if (!memoryResults.childElementCount) {
          const empty = document.createElement('p');
          empty.className = 'muted';
          empty.textContent = 'No memories found.';
          memoryResults.append(empty);
        }
      } catch (error) { status.textContent = error.message; }
    });
    linked.append(linkForm, memoryResults);
    for (const memory of person.linked_memories) {
      const card = document.createElement('article');
      const heading = document.createElement('h3'); heading.textContent = memory.title || `Memory #${memory.id}`;
      const content = document.createElement('pre'); content.textContent = memory.content;
      const source = sourceLink(memory);
      const unlink = document.createElement('button'); unlink.className = 'secondary'; unlink.textContent = 'Unlink';
      unlink.addEventListener('click', async () => {
        try {
          await request(`/api/people/${person.id}/unlink`, { memory_id: memory.id });
          await loadPerson(person.id);
        } catch (error) { status.textContent = error.message; }
      });
      card.append(heading, content); if (source) card.append(source); card.append(unlink); linked.append(card);
    }
    app.append(linked);

    const conversations = section('Conversations');
    const notes = [...person.conversations].sort((left, right) => left.created_at.localeCompare(right.created_at) || left.id - right.id);
    if (!notes.length) {
      const empty = document.createElement('p'); empty.className = 'muted';
      empty.textContent = 'No conversation notes yet.'; conversations.append(empty);
    }
    for (const note of notes) {
      const card = document.createElement('article');
      card.id = `conversation-${note.id}`;
      const date = document.createElement('div'); date.className = 'muted'; date.textContent = note.created_at;
      const text = document.createElement('textarea'); text.value = note.content;
      const save = document.createElement('button'); save.textContent = 'Save note';
      save.addEventListener('click', async () => {
        try {
          await request(`/api/people/${person.id}/notes/${note.id}`, { content: text.value });
          await loadPerson(person.id);
        } catch (error) { status.textContent = error.message; }
      });
      const toggle = document.createElement('button'); toggle.className = 'secondary';
      toggle.textContent = note.pinned ? 'Unpin' : 'Pin';
      toggle.addEventListener('click', async () => {
        try {
          await request(`/api/people/${person.id}/notes/${note.id}`, { pinned: !note.pinned });
          await loadPerson(person.id);
        } catch (error) { status.textContent = error.message; }
      });
      card.append(date, text); const source = sourceLink(note); if (source) card.append(source);
      for (const memory of note.memories) {
        const context = document.createElement('div'); context.className = 'muted';
        context.textContent = `Linked memory #${memory.id}: ${memory.title || memory.content}`;
        const contextSource = sourceLink(memory);
        if (contextSource) context.append(contextSource);
        card.append(context);
      }
      card.append(save, toggle); conversations.append(card);
    }
    app.append(conversations);
  } catch (error) { status.textContent = error.message; }
}

if (pathPerson) loadPerson(pathPerson[1]);
else if (queryName) {
  request('/api/people?name=' + encodeURIComponent(queryName))
    .then(person => { history.replaceState({}, '', `/people/${person.id}`); loadPerson(person.id); })
    .catch(() => loadList(queryName));
} else loadList();

window.addEventListener('popstate', () => {
  const currentPerson = location.pathname.match(/^\/people\/(\d+)$/);
  if (currentPerson) loadPerson(currentPerson[1]);
  else loadList(new URLSearchParams(location.search).get('q') || '');
});
</script>
</body>
</html>'''


_INBOX_PAGE = r'''<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Memory Hub Daily Review</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
form, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
label { display: block; margin: .6rem 0; }
input, textarea { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
textarea { min-height: 5rem; }
button { padding: .5rem .7rem; margin: .2rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
.muted { color: #65717e; font-size: .9rem; }
.pill { display: inline-block; background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; margin: .15rem; }
.related { border-left: 3px solid #d1d8df; padding: .4rem .7rem; margin: .4rem 0; }
a { color: #145fc0; }
pre { white-space: pre-wrap; font: inherit; }
</style>
<body>
<h1>Daily memory review</h1>
<p><a href="/">Search memories</a> · <a href="/capture">Capture page</a> · <a href="/people">People</a> · <a href="/profiles/">Profiles</a></p>
<form id="capture">
  <label>Capture a thought, link, or decision<textarea name="content" required></textarea></label>
  <label>Tags (comma separated)<input name="tags"></label>
  <label>Source<input name="source" placeholder="meeting, browser, etc."></label>
  <label>Source URL<input name="source_url" type="url" placeholder="https://example.com/article"></label>
  <button>Capture</button>
</form>
<div id="status" class="muted"></div>
<main id="items"></main>
<script>
const status = document.querySelector('#status');
const items = document.querySelector('#items');
const captureForm = document.querySelector('#capture');
async function request(path, data) {
  const response = await fetch(path, {
    method: data ? 'POST' : 'GET',
    headers: data ? { 'Content-Type': 'application/json' } : {},
    body: data ? JSON.stringify(data) : undefined,
  });
  const value = await response.json();
  if (!response.ok) throw Error(value.error || 'Request failed');
  return value;
}
function render(item) {
  const article = document.createElement('article');
  const heading = document.createElement('h2');
  heading.textContent = `Inbox #${item.id}`;
  const date = document.createElement('div');
  date.className = 'muted';
  date.textContent = `${item.captured_at} · ${item.source || 'No source'}`;
  const content = document.createElement('pre');
  content.textContent = item.content;
  article.append(heading, date, content);
  if (item.source_url && /^https?:\/\//i.test(item.source_url)) {
    const source = document.createElement('a');
    source.href = item.source_url;
    source.rel = 'noreferrer';
    source.textContent = 'Open source URL';
    article.append(source);
  }
  for (const tag of item.tags || []) {
    const pill = document.createElement('span');
    pill.className = 'pill'; pill.textContent = `#${tag}`; article.append(pill);
  }
  for (const memory of item.related_memories || []) {
    const related = document.createElement('div');
    related.className = 'related';
    const link = document.createElement('a');
    link.href = `/records/${memory.id}`;
    link.textContent = `Memory #${memory.id}: ${memory.title || memory.snippet || memory.content}`;
    related.append(link);
    article.append(related);
  }
  const actions = document.createElement('p');
  for (const [label, action] of [
    ['Edit', async () => { const text = prompt('Edit inbox item', item.content); if (text !== null) await request(`/api/inbox/${item.id}/edit`, { content: text }); }],
    ['Tags', async () => { const text = prompt('Tags, comma separated', (item.tags || []).join(', ')); if (text !== null) await request(`/api/inbox/${item.id}/tag`, { tags: text.split(',').map(tag => tag.trim()).filter(Boolean) }); }],
    ['Promote', async () => { await request(`/api/inbox/${item.id}/promote`, {}); }],
    ['Archive', async () => { await request(`/api/inbox/${item.id}/archive`, {}); }],
  ]) {
    const button = document.createElement('button'); button.textContent = label;
    button.addEventListener('click', async () => { try { await action(); await load(); } catch (error) { status.textContent = error.message; } });
    actions.append(button);
  }
  article.append(actions);
  return article;
}
async function load() {
  items.replaceChildren();
  try {
    const values = await request('/api/inbox?date=today');
    status.textContent = values.length ? `${values.length} item${values.length === 1 ? '' : 's'} to review today` : 'Inbox clear for today.';
    for (const item of values) items.append(render(item));
  } catch (error) { status.textContent = error.message; }
}
captureForm.addEventListener('submit', async event => {
  event.preventDefault(); const form = new FormData(captureForm);
  try {
    await request('/api/inbox', {
      content: form.get('content'),
      tags: String(form.get('tags') || '').split(',').map(tag => tag.trim()).filter(Boolean),
      source: form.get('source') || null,
      source_url: form.get('source_url') || null,
    });
    captureForm.reset(); await load();
  } catch (error) { status.textContent = error.message; }
});
load();
</script>
</body>
</html>'''


def create_handler(
    store: MemoryStore,
    profile_store: object | None = None,
    inbox: InboxStore | None = None,
    people_store: PeopleStore | None = None,
) -> type[BaseHTTPRequestHandler]:
    """Bind the local HTTP routes to a store."""
    if profile_store is None:
        from memory_hub.profiles import ProfileStore

        profile_store = ProfileStore(store.db_path)
    packs = ContextPackStore(store.db_path)
    inbox_store = inbox or InboxStore(store.db_path)
    people_data = people_store or PeopleStore(store.db_path)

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

        def _body_json(self) -> dict[str, object]:
            length = int(self.headers.get("Content-Length", "0"))
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict):
                raise ValueError("request body must be a JSON object")
            return value

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/capture":
                self._send(200, _CAPTURE_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/timeline":
                self._send(200, _TIMELINE_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/inbox":
                self._send(200, _INBOX_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/people" or (
                parsed.path.startswith("/people/")
                and parsed.path.removeprefix("/people/").isdigit()
            ):
                self._send(200, _PEOPLE_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/api/people":
                values = parse_qs(parsed.query)
                name = values.get("name", [None])[0]
                query = values.get("q", [None])[0]
                try:
                    if name is not None:
                        person = people_data.show(name)
                        self._json(
                            200 if person is not None else 404,
                            person if person is not None else {"error": "Person not found"},
                        )
                    else:
                        self._json(200, people_data.find(query or ""))
                except ValueError as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path.startswith("/api/people/"):
                parts = parsed.path.strip("/").split("/")
                if len(parts) == 3:
                    person = people_data.show(unquote(parts[2]))
                    self._json(
                        200 if person is not None else 404,
                        person if person is not None else {"error": "Person not found"},
                    )
                    return
            if parsed.path in {"/api/inbox", "/api/inbox/review"}:
                values = parse_qs(parsed.query)
                try:
                    items = inbox_store.review(
                        on=values.get("date", ["today"])[0],
                        limit=int(values.get("limit", ["100"])[0]),
                    )
                    self._json(200, items)
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path.startswith("/api/inbox/"):
                item_id = parsed.path.removeprefix("/api/inbox/")
                item = inbox_store.get(item_id)
                self._json(200 if item is not None else 404, item or {"error": "Inbox item not found"})
                return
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
            if parsed.path == "/api/context-packs":
                self._json(200, packs.list())
                return
            if parsed.path.startswith("/api/context-packs/"):
                pack_path = unquote(parsed.path.removeprefix("/api/context-packs/"))
                if pack_path.endswith("/markdown"):
                    pack_id = pack_path.removesuffix("/markdown")
                    pack = packs.get(pack_id)
                    if pack is None:
                        self._json(404, {"error": "Context pack not found"})
                    else:
                        self._send(200, packs.render(pack_id), "text/markdown; charset=utf-8")
                    return
                pack = packs.get(pack_path)
                self._json(200 if pack is not None else 404, pack or {"error": "Context pack not found"})
                return
            if parsed.path in {"/api/search", "/api/timeline"}:
                values = parse_qs(parsed.query)
                query = values.get("q", values.get("query", values.get("text", [""])))[0]
                try:
                    if parsed.path == "/api/timeline":
                        timeline = store.timeline(
                            query,
                            tags=values.get("tag", []),
                            after=values.get("after", values.get("from", [None]))[0],
                            before=values.get("before", values.get("to", [None]))[0],
                            basis=values.get("basis", values.get("date_basis", ["capture"]))[0],
                        )
                        for group in timeline["groups"]:
                            for record in group["results"]:
                                record.setdefault(
                                    "source_action",
                                    {"label": "Open source record", "href": f"/records/{record['id']}"},
                                )
                        self._json(200, timeline)
                        return
                    options = {
                        "limit": int(values.get("limit", ["20"])[0]),
                        "tags": values.get("tag", []),
                        "after": values.get("after", [None])[0],
                        "before": values.get("before", [None])[0],
                        "person": values.get("person", [None])[0],
                        "project": values.get("project", [None])[0],
                    }
                    if values.get("timeline") == ["1"]:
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
            if parsed.path in {"/api/capture-url/preview", "/api/capture-url"}:
                try:
                    from memory_hub.web_capture import capture_url, save_page

                    payload = self._body_json()
                    url = payload.get("url")
                    note = payload.get("note", "")
                    tags = payload.get("tags", [])
                    development_mode = payload.get("development_mode", False)
                    if not isinstance(url, str) or not url.strip():
                        raise ValueError("url is required")
                    if not isinstance(note, str):
                        raise ValueError("note must be a string")
                    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                        raise ValueError("tags must be a list of strings")
                    if not isinstance(development_mode, bool):
                        raise ValueError("development_mode must be a boolean")
                    page = capture_url(url, allow_local=development_mode)
                    if parsed.path.endswith("/preview"):
                        self._json(200, page)
                    else:
                        self._json(201, save_page(store, page, note=note, tags=tags))
                except (ValueError, TypeError, OSError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "invalid capture request"})
                return
            if parsed.path == "/api/people" or parsed.path.startswith("/api/people/"):
                try:
                    payload = self._body_json()
                    if parsed.path == "/api/people":
                        name = payload.get("name")
                        display_name = payload.get("display_name")
                        aliases = payload.get("aliases", [])
                        if not isinstance(name, str):
                            raise ValueError("name is required")
                        if display_name is not None and not isinstance(display_name, str):
                            raise ValueError("display_name must be a string")
                        if not isinstance(aliases, list) or not all(
                            isinstance(alias, str) for alias in aliases
                        ):
                            raise ValueError("aliases must be a list of strings")
                        self._json(201, people_data.add(
                            name, display_name=display_name, aliases=aliases
                        ))
                        return

                    parts = parsed.path.strip("/").split("/")
                    if len(parts) == 3:
                        person_id = unquote(parts[2])
                        display_name = payload.get("display_name")
                        aliases = payload.get("aliases")
                        if display_name is not None and not isinstance(display_name, str):
                            raise ValueError("display_name must be a string")
                        if aliases is not None and (
                            not isinstance(aliases, list)
                            or not all(isinstance(alias, str) for alias in aliases)
                        ):
                            raise ValueError("aliases must be a list of strings")
                        person = people_data.update(
                            person_id,
                            display_name=display_name,
                            aliases=aliases,
                        )
                    elif len(parts) == 4 and parts[3] in {"link", "unlink"}:
                        memory_id = payload.get("memory_id")
                        if not isinstance(memory_id, int) or isinstance(memory_id, bool):
                            raise ValueError("memory_id must be an integer")
                        if parts[3] == "link":
                            person = people_data.link_memory(unquote(parts[2]), memory_id)
                        else:
                            result = people_data.unlink_memory(unquote(parts[2]), memory_id)
                            person = (
                                None if result is None else
                                {"person_id": unquote(parts[2]), "memory_id": memory_id, "unlinked": result}
                            )
                    elif len(parts) == 4 and parts[3] == "notes":
                        content = payload.get("content")
                        memory_ids = payload.get("memory_ids", [])
                        pinned = payload.get("pinned", False)
                        if not isinstance(content, str):
                            raise ValueError("content is required")
                        if not isinstance(memory_ids, list) or not all(
                            isinstance(memory_id, int) and not isinstance(memory_id, bool)
                            for memory_id in memory_ids
                        ):
                            raise ValueError("memory_ids must be a list of integers")
                        if not isinstance(pinned, bool):
                            raise ValueError("pinned must be a boolean")
                        person = people_data.note(
                            unquote(parts[2]), content, memory_ids=memory_ids,
                            follow_up=payload.get("follow_up"),
                            commitment=payload.get("commitment"), pinned=pinned,
                        )
                        if person is not None:
                            self._json(201, person)
                            return
                    elif len(parts) == 5 and parts[3] == "notes":
                        note_id = parts[4]
                        content = payload.get("content")
                        pinned = payload.get("pinned")
                        if content is not None and not isinstance(content, str):
                            raise ValueError("content must be a string")
                        if pinned is not None and not isinstance(pinned, bool):
                            raise ValueError("pinned must be a boolean")
                        person = people_data.edit_note(
                            note_id, content=content, pinned=pinned, person_id=unquote(parts[2])
                        )
                    else:
                        self._json(404, {"error": "Not found"})
                        return
                    self._json(
                        200 if person is not None else 404,
                        person if person is not None else {"error": "Person or note not found"},
                    )
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "invalid request"})
                return
            if parsed.path == "/api/inbox" or parsed.path.startswith("/api/inbox/"):
                try:
                    payload = self._body_json()
                    if parsed.path == "/api/inbox":
                        content = payload.get("content")
                        if not isinstance(content, str):
                            raise ValueError("content is required")
                        tags = payload.get("tags")
                        source_url = payload.get("source_url")
                        source = payload.get("source")
                        if tags is not None and (
                            not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
                        ):
                            raise ValueError("tags must be a list of strings")
                        if source_url is not None and not isinstance(source_url, str):
                            raise ValueError("source_url must be a string")
                        if source is not None and not isinstance(source, str):
                            raise ValueError("source must be a string")
                        self._json(201, inbox_store.capture(
                            content, tags=tags, source_url=source_url, source=source
                        ))
                        return

                    parts = parsed.path.strip("/").split("/")
                    if len(parts) != 4:
                        self._json(404, {"error": "Not found"})
                        return
                    item_id, action = parts[2], parts[3]
                    if action == "edit":
                        content = payload.get("content")
                        if not isinstance(content, str):
                            raise ValueError("content is required")
                        result = inbox_store.edit(item_id, content)
                    elif action == "tag":
                        tags = payload.get("tags")
                        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                            raise ValueError("tags must be a list of strings")
                        result = inbox_store.tag(item_id, tags)
                    elif action == "archive":
                        result = inbox_store.archive(item_id)
                    elif action == "promote":
                        title = payload.get("title")
                        tags = payload.get("tags")
                        if title is not None and not isinstance(title, str):
                            raise ValueError("title must be a string")
                        if tags is not None and (
                            not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags)
                        ):
                            raise ValueError("tags must be a list of strings")
                        result = inbox_store.promote(item_id, title=title, tags=tags)
                    else:
                        self._json(404, {"error": "Not found"})
                        return
                    if result is None:
                        self._json(404, {"error": "Inbox item not found"})
                    else:
                        self._json(200, result)
                except (ValueError, TypeError, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/profiles":
                try:
                    payload = self._body_json()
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
                return
            if parsed.path.startswith("/api/records/"):
                parts = parsed.path.strip("/").split("/")
                if len(parts) == 4 and parts[1] == "records" and parts[3] == "occurrence-date":
                    try:
                        payload = self._body_json()
                        occurrence_date = payload.get("occurrence_date")
                        if "occurrence_date" not in payload:
                            raise ValueError("occurrence_date is required")
                        if occurrence_date is not None and not isinstance(occurrence_date, str):
                            raise ValueError("occurrence_date must be a date string or null")
                        record = store.set_occurrence_date(unquote(parts[2]), occurrence_date)
                        self._json(
                            200 if record is not None else 404,
                            record if record is not None else {"error": "Record not found"},
                        )
                    except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                        self._json(400, {"error": str(error) or "invalid request"})
                    return
            if parsed.path not in {"/api/context-packs", "/api/context-packs/preview"}:
                self._json(404, {"error": "Not found"})
                return
            try:
                payload = self._body_json()
                memory_ids = [int(memory_id) for memory_id in payload.get("memory_ids", [])]
                if parsed.path.endswith("/preview"):
                    memories = [memory for memory_id in memory_ids if (memory := store.get(memory_id))]
                    draft = {
                        "name": payload.get("name", "Context pack"),
                        "memory_ids": [memory["id"] for memory in memories],
                        "memories": memories,
                        "sections": payload.get("sections", {}),
                        "word_target": payload.get("word_target", 500),
                    }
                    self._json(200, {"markdown": packs.render(draft)})
                    return
                pack = packs.save(
                    str(payload.get("name", "")),
                    memory_ids,
                    payload.get("sections", {}),
                    word_target=int(payload.get("word_target", 500)),
                    pack_id=payload.get("pack_id"),
                )
                self._json(200, pack)
            except (ValueError, TypeError, KeyError, sqlite3.Error, json.JSONDecodeError) as error:
                self._json(400, {"error": str(error)})

        def log_message(self, format: str, *args: object) -> None:
            return

    return Handler


def run_server(db_path: str, host: str = "127.0.0.1", port: int = 8765) -> None:
    """Serve the search UI and API on localhost."""
    from memory_hub.profiles import ProfileStore

    store = MemoryStore(db_path)
    profiles = ProfileStore(db_path)
    inbox = InboxStore(db_path)
    people = PeopleStore(db_path)
    server = HTTPServer((host, port), create_handler(store, profiles, inbox, people))
    print(f"Memory Hub search: http://{host}:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        profiles.close()
        inbox.close()
        people.close()
        store.close()
