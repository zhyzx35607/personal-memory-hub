"""Small browser and JSON API for searching local memories."""

from __future__ import annotations

import calendar
import csv
import html
import io
import json
import mimetypes
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from memory_hub.bookmark_import import parse_bookmark_html, preview_bookmarks
from memory_hub.bookmark_urls import bookmark_url_key
from memory_hub.context_cards import build_context_card
from memory_hub.context_packs import ContextPackStore
from memory_hub.daily_review import (
    daily_entries,
    get_today_review,
    render_weekly_review_markdown,
    update_today_review,
    weekly_review,
)
from memory_hub.export import (
    export_memories,
)
from memory_hub.export import (
    render_json as render_export_json,
)
from memory_hub.export import (
    render_markdown as render_export_markdown,
)
from memory_hub.inbox import InboxStore
from memory_hub.markdown_bundle import render_bundle
from memory_hub.memory_context_pack import build_memory_context_pack
from memory_hub.memory_map.store import MemoryMapStore
from memory_hub.on_this_day import on_this_day_review
from memory_hub.people import PeopleStore
from memory_hub.project_packs import ProjectPackStore
from memory_hub.reading_queue import ReadingQueueStore
from memory_hub.related_memories import RelatedMemoryStore
from memory_hub.review_cards import ReviewCardStore
from memory_hub.smart_collections import SmartCollectionStore
from memory_hub.store import MemoryStore
from memory_hub.topic_digest import TopicDigestStore
from memory_hub.voice_capture import save_audio, stored_audio_path, transcribe_audio
from memory_hub.weekly_digest import (
    generate_weekly_digest,
    get_weekly_report,
    render_markdown,
    save_weekly_report,
)

_MAX_VOICE_UPLOAD_BYTES = 25 * 1024 * 1024
_CONTEXT_CARD_PREVIEW_TTL_SECONDS = 300

_TOPIC_DIGEST_LIST_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>已保存的主题摘要 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 860px; margin: 2rem auto; padding: 0 1rem; }
article, section { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
input, button { font: inherit; padding: .55rem .7rem; border: 1px solid #b9c2cc; border-radius: 5px; }
button { background: #145fc0; color: white; cursor: pointer; }
a { color: #145fc0; }
.muted { color: #65717e; font-size: .9rem; }
</style>
<body>
<p><a href="/">返回个人记忆库</a></p>
<h1>已保存的主题摘要</h1>
<form action="/topic-digests" method="get"><label>搜索摘要 <input name="q" value="__QUERY__" placeholder="标题或正文"></label> <button type="submit">搜索</button></form>
<main>__ITEMS__</main>
</body>
</html>'''

_TOPIC_DIGEST_DETAIL_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ · 主题摘要</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 860px; margin: 2rem auto; padding: 0 1rem; }
section, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
label { display: block; margin: .8rem 0; }
input, textarea, button { font: inherit; }
input, textarea { display: block; width: 100%; box-sizing: border-box; padding: .6rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .25rem; }
textarea { min-height: 18rem; }
button { padding: .55rem .7rem; border: 0; border-radius: 5px; background: #145fc0; color: white; cursor: pointer; }
button:disabled { opacity: .6; cursor: wait; }
li { margin: .65rem 0; }
a { color: #145fc0; }
.muted { color: #65717e; font-size: .9rem; }
</style>
<body data-digest-id="__ID__">
<p><a href="/topic-digests">返回摘要列表</a> · <a href="/">个人记忆库</a></p>
<h1>编辑主题摘要</h1>
<section>
  <label>摘要标题<input id="digest-title" value="__TITLE__"></label>
  <label>摘要正文（Markdown）<textarea id="digest-body">__BODY__</textarea></label>
  <h2>引用的原始记忆</h2>
  <ul id="digest-memories">__MEMORIES__</ul>
  <label>添加引用：搜索记忆<input id="memory-query" placeholder="输入关键词"></label>
  <button id="memory-search" type="button">搜索记忆</button>
  <div id="memory-results"></div>
  <p><button id="digest-save" type="button">保存摘要</button> <span id="digest-status" class="muted" aria-live="polite"></span></p>
</section>
<script>
const digestId = document.body.dataset.digestId;
const status = document.querySelector('#digest-status');
const memories = document.querySelector('#digest-memories');

function addMemory(memory) {
  if (memories.querySelector(`[data-memory-id="${CSS.escape(String(memory.id))}"]`)) return;
  const item = document.createElement('li');
  item.dataset.memoryId = memory.id;
  const link = document.createElement('a');
  link.href = `/records/${encodeURIComponent(memory.id)}`;
  link.textContent = memory.title || `记忆 #${memory.id}`;
  const remove = document.createElement('button');
  remove.type = 'button';
  remove.textContent = '移除引用';
  remove.addEventListener('click', () => item.remove());
  item.append(link, document.createTextNode(` · ${memory.created_at || ''} `), remove);
  memories.append(item);
}

memories.querySelectorAll('[data-remove-memory]').forEach(button => {
  button.addEventListener('click', () => button.closest('li').remove());
});

document.querySelector('#memory-search').addEventListener('click', async () => {
  const results = document.querySelector('#memory-results');
  results.replaceChildren();
  const query = document.querySelector('#memory-query').value.trim();
  if (!query) { status.textContent = '请输入搜索词。'; return; }
  try {
    const response = await fetch('/api/search?' + new URLSearchParams({ q: query, limit: '30' }));
    const data = await response.json();
    if (!response.ok) throw Error(data.error || '无法搜索记忆');
    for (const memory of data.results || []) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = `加入：${memory.title || `记忆 #${memory.id}`}`;
      button.disabled = Boolean(memories.querySelector(`[data-memory-id="${CSS.escape(String(memory.id))}"]`));
      button.addEventListener('click', () => { addMemory(memory); button.disabled = true; });
      results.append(button, document.createTextNode(' '));
    }
    status.textContent = `找到 ${(data.results || []).length} 条记忆。`;
  } catch (error) { status.textContent = error.message; }
});

document.querySelector('#digest-save').addEventListener('click', async () => {
  const button = document.querySelector('#digest-save');
  button.disabled = true;
  status.textContent = '正在保存…';
  try {
    const response = await fetch(`/api/topic-digests/${digestId}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: document.querySelector('#digest-title').value,
        body: document.querySelector('#digest-body').value,
        memory_ids: [...memories.querySelectorAll('[data-memory-id]')].map(item => Number(item.dataset.memoryId)),
      }),
    });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || '无法保存主题摘要');
    status.textContent = '摘要已保存。';
  } catch (error) { status.textContent = error.message; }
  finally { button.disabled = false; }
});
</script>
</body>
</html>'''

_VOICE_CAPTURE_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>语音备忘 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 760px; margin: 2rem auto; padding: 0 1rem; }
article, section { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
label { display: block; margin: .8rem 0; font-size: .9rem; }
input, textarea { display: block; width: 100%; box-sizing: border-box; padding: .6rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .25rem; font: inherit; }
textarea { min-height: 10rem; }
button { padding: .65rem .9rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
button:disabled { opacity: .6; cursor: wait; }
.muted { color: #65717e; font-size: .9rem; }
.actions { display: flex; gap: .6rem; align-items: center; flex-wrap: wrap; }
audio { display: block; width: 100%; margin: .5rem 0; }
a { color: #145fc0; }
</style>
<body>
<p><a href="/">返回个人记忆库</a></p>
<h1>语音备忘</h1>
<p class="muted">上传语音后查看并编辑转写文本，再确认保存为可搜索的记忆。</p>
<section>
  <label>选择语音文件（最大 25 MiB）<input id="audio-file" type="file" accept="audio/*,.m4a,.aac,.flac,.mp3,.ogg,.wav,.webm" required></label>
  <div class="actions"><button id="transcribe" type="button">上传并转写</button></div>
  <p id="status" class="muted" aria-live="polite"></p>
</section>
<section id="preview" hidden>
  <h2>转写预览</h2>
  <audio id="audio-preview" controls preload="metadata"></audio>
  <form id="save-form">
    <label>标题<input id="title" required maxlength="200" placeholder="例如：产品灵感"></label>
    <label>标签（用逗号分隔）<input id="tags" placeholder="灵感, 待办"></label>
    <label>转写文本<textarea id="transcript" required></textarea></label>
    <div class="actions"><button id="save" type="submit">确认保存为记忆</button></div>
  </form>
</section>
<script>
const fileInput = document.querySelector('#audio-file');
const transcribeButton = document.querySelector('#transcribe');
const saveForm = document.querySelector('#save-form');
const saveButton = document.querySelector('#save');
const preview = document.querySelector('#preview');
const audioPreview = document.querySelector('#audio-preview');
const status = document.querySelector('#status');
let audioName = '';

fileInput.addEventListener('change', () => {
  audioName = '';
  preview.hidden = true;
  audioPreview.removeAttribute('src');
  audioPreview.load();
});

transcribeButton.addEventListener('click', async () => {
  const file = fileInput.files[0];
  if (!file) { status.textContent = '请先选择语音文件。'; return; }
  transcribeButton.disabled = true;
  fileInput.disabled = true;
  status.textContent = '正在上传并转写，首次运行可能需要下载本地模型。';
  try {
    const formData = new FormData();
    formData.append('audio', file);
    const response = await fetch('/api/voice-capture/transcribe', { method: 'POST', body: formData });
    const result = await response.json();
    if (!response.ok) throw Error(result.error || '转写失败');
    audioName = result.audio_name;
    document.querySelector('#transcript').value = result.transcript;
    audioPreview.src = `/voice-audio/${encodeURIComponent(audioName)}`;
    preview.hidden = false;
    status.textContent = '转写完成，请检查文本并确认保存。';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    transcribeButton.disabled = false;
    fileInput.disabled = false;
  }
});

saveForm.addEventListener('submit', async event => {
  event.preventDefault();
  if (!audioName) { status.textContent = '请先上传并转写语音。'; return; }
  saveButton.disabled = true;
  status.textContent = '正在保存记忆…';
  try {
    const tags = document.querySelector('#tags').value.split(/[，,]/).map(tag => tag.trim()).filter(Boolean);
    const response = await fetch('/api/voice-capture/save', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ audio_name: audioName, transcript: document.querySelector('#transcript').value,
        title: document.querySelector('#title').value, tags }),
    });
    const record = await response.json();
    if (!response.ok) throw Error(record.error || '保存失败');
    status.replaceChildren(document.createTextNode('已保存。 '));
    const link = document.createElement('a');
    link.href = `/records/${record.id}`;
    link.textContent = '打开记忆详情';
    status.append(link);
  } catch (error) {
    status.textContent = error.message;
  } finally {
    saveButton.disabled = false;
  }
});
</script>
</body>
</html>'''

_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>个人记忆库搜索</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 1280px; margin: 2rem auto; padding: 0 1rem; }
.app-layout { display: grid; grid-template-columns: 220px minmax(0, 1fr); gap: 1rem; align-items: start; }
.app-main { min-width: 0; }
.collection-sidebar { position: sticky; top: 1rem; background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; }
.collection-sidebar h2 { margin: 0 0 .4rem; font-size: 1.1rem; }
.collection-list { display: grid; gap: .35rem; margin-top: .8rem; }
.collection-list a { display: block; padding: .4rem .5rem; border-radius: 5px; text-decoration: none; overflow-wrap: anywhere; }
.collection-list a:hover { background: #edf2f7; }
.collection-actions { display: flex; align-items: end; gap: .6rem; flex-wrap: wrap; background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
.collection-actions label { flex: 1 1 220px; }
.collection-edit { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
.collection-edit p { margin: .3rem 0; }
@media (max-width: 760px) { .app-layout { grid-template-columns: 1fr; } .collection-sidebar { position: static; } }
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
.bundle-choice { display: flex; align-items: start; gap: .45rem; margin: .65rem 0; }
.bundle-choice input { width: auto; margin: .2rem 0; }
.export-choice { display: flex; align-items: start; gap: .45rem; margin: .65rem 0; }
.export-choice input { width: auto; margin: .2rem 0; }
.bookmark-choice { display: flex; align-items: start; gap: .45rem; margin: .4rem 0; }
.bookmark-choice input { width: auto; margin: .2rem 0; }
.bookmark-folder { margin: .35rem 0; }
.bundle-selected { border-top: 1px solid #dce1e6; padding-top: .7rem; margin-top: .7rem; }
.bundle-selected label { display: block; font-weight: 600; }
.bundle-selected textarea { min-height: 3.5rem; }
.meta { display: flex; gap: .4rem; flex-wrap: wrap; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
mark { background: #ffdf74; }
.neighbor { border-left: 3px solid #d1d8df; padding: .4rem .7rem; margin: .4rem 0; }
.transcript { display: grid; gap: .65rem; margin: .6rem 0; }
.transcript-message { border-left: 3px solid #9eb6d0; background: #f8fafc; padding: .55rem .75rem; }
.transcript-message p, .transcript-message pre { margin: .35rem 0 0; }
.transcript-heading { color: #526171; font-size: .88rem; font-weight: 600; }
a { color: #145fc0; }
pre { white-space: pre-wrap; font: inherit; }
textarea { display: block; width: 100%; box-sizing: border-box; min-height: 4rem; margin: .2rem 0 .7rem; }
</style>
<body>
<div class="app-layout">
<aside class="collection-sidebar" aria-labelledby="collections-title">
  <h2 id="collections-title">智能集合</h2>
  <p class="muted">保存搜索条件，随时查看最新匹配的记忆。</p>
  <nav id="smart-collection-list" class="collection-list" aria-label="已保存的智能集合"></nav>
</aside>
<div class="app-main">
<h1>个人记忆库</h1>
<p><a href="/review" id="review-link">今日复习</a> · <a href="/today-review">今日回顾</a> · <a href="/on-this-day">往年今日</a> · <a href="/daily-review">按日回顾</a> · <a href="/weekly-review">每周回顾</a> · <a href="/reading-queue">待读清单</a> · <a href="/duplicates">相似记忆审阅</a> · <a href="/timeline">时间线</a> · <a href="/weekly-digest">知识周报</a> · <a href="/people">联系人</a> · <a href="/inbox">收件箱</a> · <a href="/voice-capture">语音备忘</a> · <a href="/project-packs">项目资料包</a> · <a href="#bookmark-import">导入书签</a></p>
<p class="muted">搜索笔记与收件箱记录，并查看时间线和来源上下文。</p>
<section class="pack-controls" aria-labelledby="on-this-day-home-title">
  <h2 id="on-this-day-home-title">往年今日</h2>
  <p id="on-this-day-home-status" class="muted" aria-live="polite">正在查找今天的往年记忆…</p>
  <div id="on-this-day-home-results"></div>
  <p><a id="on-this-day-home-more" href="/on-this-day">查看全部往年记忆与筛选</a></p>
</section>
<section class="pack-controls" aria-labelledby="quick-inbox-title">
  <h2 id="quick-inbox-title">快速收集 <span id="inbox-open-count" class="muted"></span></h2>
  <form id="quick-inbox-form">
    <label>先记下来，稍后再整理<textarea id="quick-inbox-content" required placeholder="写下一句话，或粘贴网页链接" rows="2"></textarea></label>
    <div class="pack-actions"><button>保存到收集箱</button><a href="/inbox">查看全部收集</a></div>
  </form>
  <p id="quick-inbox-status" class="muted" aria-live="polite"></p>
  <div id="inbox-recent" aria-live="polite"></div>
</section>
<section class="pack-controls" id="bookmark-import" aria-labelledby="bookmark-import-title">
  <h2 id="bookmark-import-title">导入浏览器书签</h2>
  <p class="muted">选择浏览器导出的书签 HTML，先检查标题和文件夹层级，再确认导入。不会抓取网页正文。</p>
  <label>书签 HTML 文件<input id="bookmark-file" type="file" accept=".html,.htm,text/html"></label>
  <label>导入后添加标签（可选，用逗号分隔）<input id="bookmark-tags" placeholder="待读, 技术"></label>
  <label class="bookmark-choice"><input id="bookmark-skip-existing" type="checkbox" checked>跳过已存在的相同链接</label>
  <p class="muted">同一文件中的重复链接只保存一条记忆，保留所选的全部标题和文件夹。取消跳过后，会把新标题、文件夹和标签合并到已有记忆。</p>
  <div class="pack-actions"><button id="bookmark-preview-button" type="button">预览书签</button><button id="bookmark-import-button" type="button" disabled>确认导入</button></div>
  <p id="bookmark-status" class="muted" aria-live="polite"></p>
  <div id="bookmark-preview"></div>
</section>
<section class="pack-controls" aria-labelledby="packs-title">
  <h2 id="packs-title">上下文包</h2>
  <p class="muted">选择并排序记忆，编辑简报内容，然后预览并导出已保存的 Markdown。</p>
  <div class="pack-layout">
    <div>
      <label>查找记忆<input id="pack-search" placeholder="项目名称或关键词"></label>
      <div class="pack-actions"><button id="pack-search-button" type="button">搜索记忆</button></div>
      <div id="pack-search-results"></div>
      <h3>已选记忆</h3>
      <div id="pack-selected"></div>
    </div>
    <div>
      <label>已保存的上下文包<select id="pack-saved"><option value="">选择已保存的上下文包…</option></select></label>
      <div class="pack-actions"><button id="pack-open" class="secondary" type="button">打开</button></div>
      <label>上下文包名称<input id="pack-name" placeholder="项目发布"></label>
      <label>输出字数目标<input id="pack-target" type="number" min="50" max="10000" step="50" value="500"></label>
      <div class="pack-section"><label for="pack-background">项目背景</label><textarea id="pack-background"></textarea></div>
      <div class="pack-section"><label for="pack-decisions">已作决定</label><textarea id="pack-decisions"></textarea></div>
      <div class="pack-section"><label for="pack-constraints">约束条件</label><textarea id="pack-constraints"></textarea></div>
      <div class="pack-section"><label for="pack-open-questions">待解决问题</label><textarea id="pack-open-questions"></textarea></div>
      <div class="pack-actions">
        <button id="pack-new" class="secondary" type="button">新建上下文包</button>
        <button id="pack-preview-button" type="button">预览</button>
        <button id="pack-save-button" type="button">保存上下文包</button>
        <button id="pack-copy" class="secondary" type="button">复制</button>
        <button id="pack-download" class="secondary" type="button">下载 Markdown</button>
      </div>
    </div>
  </div>
  <div id="pack-status" class="muted" aria-live="polite"></div>
  <article class="pack-preview"><h3>Markdown 预览</h3><pre id="pack-markdown"></pre></article>
</section>
<form id="search">
  <label>短语或关键词<input name="q" autofocus></label>
  <label>来源<input name="source" placeholder="链接、文件名或会话"></label>
  <label>书签文件夹<input name="folder" placeholder="例如：阅读/技术"></label>
  <label>标签<input name="tag"></label>
  <label>人物<input name="person"></label>
  <label>项目<input name="project"></label>
  <label>开始日期<input name="after" type="date"></label>
  <label>结束日期<input name="before" type="date"></label>
  <button>搜索时间线</button>
</form>
<section class="pack-controls" aria-labelledby="memory-export-title">
  <h2 id="memory-export-title">导出记忆</h2>
  <p class="muted">可导出当前关键词、来源、标签和日期筛选结果（最多 500 条），或导出已选择的单条/多条记忆。</p>
  <div class="pack-actions">
    <button id="export-filter-markdown" type="button">导出当前筛选为 Markdown</button>
    <button id="export-filter-json" class="secondary" type="button">导出当前筛选为 JSON</button>
    <button id="export-selected-markdown" type="button" disabled>导出已选为 Markdown（0）</button>
    <button id="export-selected-json" class="secondary" type="button" disabled>导出已选为 JSON（0）</button>
    <button id="export-clear-selection" class="secondary" type="button" disabled>清空已选</button>
  </div>
  <p id="export-status" class="muted" aria-live="polite"></p>
</section>
<section class="collection-actions" aria-label="保存搜索条件">
  <label>集合名称<input id="collection-name" placeholder="例如：正在阅读的机器学习资料"></label>
  <button id="save-collection" type="button">保存为智能集合</button>
  <span id="collection-save-status" class="muted" aria-live="polite"></span>
</section>
<section id="collection-edit" class="collection-edit" hidden aria-labelledby="collection-edit-title">
  <h2 id="collection-edit-title">当前智能集合</h2>
  <label>集合名称<input id="collection-rename-name" placeholder="输入集合名称"></label>
  <p id="collection-saved-filters" class="muted"></p>
  <p id="collection-draft-filters" class="muted"></p>
  <div class="pack-actions">
    <button id="update-collection" type="button">保存当前筛选条件</button>
    <button id="rename-collection" class="secondary" type="button">保存集合名称</button>
    <button id="delete-collection" class="secondary" type="button">删除集合</button>
  </div>
  <p id="collection-edit-status" class="muted" aria-live="polite"></p>
</section>
<section class="pack-controls" id="markdown-bundle" aria-labelledby="markdown-bundle-title">
  <h2 id="markdown-bundle-title">Markdown 知识包</h2>
  <label>知识包标题<input id="bundle-title" value="个人记忆知识包"></label>
  <div id="bundle-selected" aria-live="polite"><p class="muted">从下方搜索结果选择记忆。</p></div>
  <div class="pack-actions"><button id="bundle-download" type="button" disabled>下载 Markdown</button></div>
  <p id="bundle-status" class="muted" aria-live="polite"></p>
</section>
<section class="pack-controls" id="topic-digest-create" aria-labelledby="topic-digest-create-title">
  <h2 id="topic-digest-create-title">主题摘要</h2>
  <label>摘要标题<input id="topic-digest-title" value="主题摘要"></label>
  <div class="pack-actions">
    <button id="topic-digest-create-button" type="button" disabled>用已选记忆创建摘要</button>
    <a href="/topic-digests">搜索已保存的摘要</a>
  </div>
  <p id="topic-digest-create-status" class="muted" aria-live="polite"></p>
</section>
<div id="status" class="muted"></div>
<main id="results"></main>
<script>
const form = document.querySelector('#search');
const results = document.querySelector('#results');
const status = document.querySelector('#status');
const bundleSelected = document.querySelector('#bundle-selected');
const bundleTitle = document.querySelector('#bundle-title');
const bundleDownload = document.querySelector('#bundle-download');
const bundleStatus = document.querySelector('#bundle-status');
const topicDigestTitle = document.querySelector('#topic-digest-title');
const topicDigestCreateButton = document.querySelector('#topic-digest-create-button');
const topicDigestCreateStatus = document.querySelector('#topic-digest-create-status');
const selectedMemories = new Map();
const exportStatus = document.querySelector('#export-status');
const exportFilterMarkdown = document.querySelector('#export-filter-markdown');
const exportFilterJson = document.querySelector('#export-filter-json');
const exportSelectedMarkdown = document.querySelector('#export-selected-markdown');
const exportSelectedJson = document.querySelector('#export-selected-json');
const exportClearSelection = document.querySelector('#export-clear-selection');
const quickInboxForm = document.querySelector('#quick-inbox-form');
const quickInboxContent = document.querySelector('#quick-inbox-content');
const quickInboxStatus = document.querySelector('#quick-inbox-status');
const inboxOpenCount = document.querySelector('#inbox-open-count');
const inboxRecent = document.querySelector('#inbox-recent');

async function loadInboxSummary() {
  try {
    const response = await fetch('/api/inbox/summary');
    const summary = await response.json();
    if (!response.ok) throw Error(summary.error || '无法读取收集箱');
    inboxOpenCount.textContent = `· ${summary.open_count} 条未整理`;
    inboxRecent.replaceChildren();
    for (const item of summary.recent) {
      const entry = document.createElement('p');
      const link = document.createElement('a');
      link.href = '/inbox';
      link.textContent = item.content;
      entry.append(link);
      inboxRecent.append(entry);
    }
  } catch (error) {
    quickInboxStatus.textContent = error.message;
  }
}

quickInboxForm.addEventListener('submit', async event => {
  event.preventDefault();
  quickInboxStatus.textContent = '';
  try {
    const response = await fetch('/api/inbox', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content: quickInboxContent.value, source: 'web' }),
    });
    const item = await response.json();
    if (!response.ok) throw Error(item.error || '无法保存到收集箱');
    quickInboxForm.reset();
    quickInboxStatus.textContent = '已保存到收集箱。';
    await loadInboxSummary();
  } catch (error) {
    quickInboxStatus.textContent = error.message;
  }
});

loadInboxSummary();

function renderBundleSelection() {
  bundleSelected.replaceChildren();
  bundleDownload.disabled = selectedMemories.size === 0;
  topicDigestCreateButton.disabled = selectedMemories.size === 0;
  exportSelectedMarkdown.disabled = selectedMemories.size === 0;
  exportSelectedJson.disabled = selectedMemories.size === 0;
  exportClearSelection.disabled = selectedMemories.size === 0;
  exportSelectedMarkdown.textContent = `导出已选为 Markdown（${selectedMemories.size}）`;
  exportSelectedJson.textContent = `导出已选为 JSON（${selectedMemories.size}）`;
  if (!selectedMemories.size) {
    const empty = document.createElement('p');
    empty.className = 'muted';
    empty.textContent = '从下方搜索结果选择记忆。';
    bundleSelected.append(empty);
    return;
  }
  for (const [id, memory] of selectedMemories) {
    const entry = document.createElement('div');
    entry.className = 'bundle-selected';
    const heading = document.createElement('strong');
    heading.textContent = memory.title || `记忆 #${id}`;
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'secondary';
    remove.textContent = '移除';
    remove.addEventListener('click', () => {
      selectedMemories.delete(id);
      document.querySelectorAll('[data-bundle-id]').forEach(checkbox => {
        if (checkbox.dataset.bundleId === String(id)) checkbox.checked = false;
      });
      renderBundleSelection();
    });
    const label = document.createElement('label');
    label.textContent = '本次导出备注';
    const note = document.createElement('textarea');
    note.placeholder = '可选，添加仅写入本次知识包的备注';
    note.value = memory.exportNote || '';
    note.addEventListener('input', () => { memory.exportNote = note.value; });
    entry.append(heading, document.createTextNode(' '), remove, label, note);
    bundleSelected.append(entry);
  }
}

async function downloadMemoryExport(parameters, description, button) {
  button.disabled = true;
  exportStatus.textContent = `正在${description}…`;
  try {
    const response = await fetch('/api/export?' + parameters);
    if (!response.ok) {
      const error = await response.json();
      throw Error(error.error || '无法导出记忆');
    }
    const blob = await response.blob();
    const disposition = response.headers.get('Content-Disposition') || '';
    const encodedFilename = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
    const plainFilename = disposition.match(/filename="?([^";]+)"?/i)?.[1];
    const filename = encodedFilename
      ? decodeURIComponent(encodedFilename)
      : (plainFilename || 'memory-export');
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    exportStatus.textContent = `已${description}。`;
  } catch (error) {
    exportStatus.textContent = error.message;
  } finally {
    renderBundleSelection();
  }
}

function currentExportParameters(format) {
  const parameters = new URLSearchParams();
  const formData = new FormData(form);
  const query = String(formData.get('q') || '').trim();
  if (query) parameters.set('q', query);
  for (const tag of String(formData.get('tag') || '').split(/[，,]/)) {
    if (tag.trim()) parameters.append('tag', tag.trim());
  }
  for (const name of ['after', 'before', 'person', 'project', 'folder', 'source']) {
    const value = String(formData.get(name) || '').trim();
    if (value) parameters.set(name, value);
  }
  parameters.set('format', format);
  return parameters;
}

exportFilterMarkdown.addEventListener('click', () => {
  void downloadMemoryExport(
    currentExportParameters('markdown'), '导出当前筛选结果为 Markdown', exportFilterMarkdown,
  );
});

exportFilterJson.addEventListener('click', () => {
  void downloadMemoryExport(
    currentExportParameters('json'), '导出当前筛选结果为 JSON', exportFilterJson,
  );
});

exportSelectedMarkdown.addEventListener('click', () => {
  const parameters = new URLSearchParams({ format: 'markdown' });
  for (const id of selectedMemories.keys()) parameters.append('id', String(id));
  void downloadMemoryExport(parameters, '导出已选记忆为 Markdown', exportSelectedMarkdown);
});

exportSelectedJson.addEventListener('click', () => {
  const parameters = new URLSearchParams({ format: 'json' });
  for (const id of selectedMemories.keys()) parameters.append('id', String(id));
  void downloadMemoryExport(parameters, '导出已选记忆为 JSON', exportSelectedJson);
});

exportClearSelection.addEventListener('click', () => {
  selectedMemories.clear();
  document.querySelectorAll('[data-bundle-id]').forEach(checkbox => { checkbox.checked = false; });
  renderBundleSelection();
  exportStatus.textContent = '已清空所选记忆。';
});

topicDigestCreateButton.addEventListener('click', async () => {
  if (!selectedMemories.size) return;
  topicDigestCreateButton.disabled = true;
  topicDigestCreateStatus.textContent = '正在生成主题摘要…';
  try {
    const response = await fetch('/api/topic-digests', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        title: topicDigestTitle.value.trim() || '主题摘要',
        memory_ids: [...selectedMemories.keys()],
      }),
    });
    const digest = await response.json();
    if (!response.ok) throw Error(digest.error || '无法创建主题摘要');
    location.href = `/topic-digests/${digest.id}`;
  } catch (error) {
    topicDigestCreateStatus.textContent = error.message;
  } finally {
    topicDigestCreateButton.disabled = selectedMemories.size === 0;
  }
});

bundleDownload.addEventListener('click', async () => {
  if (!selectedMemories.size) return;
  bundleDownload.disabled = true;
  bundleStatus.textContent = '正在生成 Markdown 知识包…';
  try {
    const response = await fetch('/api/markdown-bundle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ids: [...selectedMemories.keys()].map(Number),
        title: bundleTitle.value,
        notes: Object.fromEntries([...selectedMemories].map(([id, memory]) => [id, memory.exportNote || ''])),
      }),
    });
    if (!response.ok) {
      const error = await response.json();
      throw Error(error.error || '无法生成 Markdown 知识包');
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `${(bundleTitle.value.trim() || '个人记忆知识包').replace(/[\\/:*?"<>|]/g, '-')}.md`;
    link.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    bundleStatus.textContent = `已导出 ${selectedMemories.size} 条记忆。`;
  } catch (error) {
    bundleStatus.textContent = error.message;
  } finally {
    bundleDownload.disabled = selectedMemories.size === 0;
  }
});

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
  link.textContent = label ? `${label}: ${value}` : value;
  return link;
}

function recordTypeLabel(value) {
  return ({ note: '笔记', inbox: '收件箱条目', conversation: '对话', person: '人物', project: '项目', bookmark: '书签' })[value] || value;
}

function profileLink(label, value, kind) {
  const link = document.createElement('a');
  link.className = 'pill';
  link.href = `/profiles/${kind}/${encodeURIComponent(value)}`;
  link.textContent = `${label}资料页`;
  return link;
}

function isConversation(record) {
  return record.record_type === 'conversation' || Boolean(record.source_conversation_id);
}

function messageLabel(message) {
  const role = message.role || message.speaker || '未知角色';
  const roleLabels = {
    user: '用户', assistant: '助手', system: '系统', developer: '开发者', tool: '工具',
  };
  const roleLabel = roleLabels[role] || role;
  const speaker = message.speaker && message.speaker !== role ? `（${message.speaker}）` : '';
  const timestamp = message.create_time || message.timestamp || '';
  return timestamp ? `${roleLabel}${speaker} · ${timestamp}` : `${roleLabel}${speaker}`;
}

function appendTranscript(target, messages, terms = [], asPre = false, withAnchors = false) {
  const transcript = document.createElement('div');
  transcript.className = 'transcript';
  let index = 0;
  for (const message of messages || []) {
    const entry = document.createElement('article');
    entry.className = 'transcript-message';
    if (withAnchors) entry.id = `message-${index}`;
    const heading = document.createElement('div');
    heading.className = 'transcript-heading';
    heading.textContent = messageLabel(message);
    entry.append(heading);
    const content = String(message.content || '').trim();
    if (content) {
      const text = document.createElement(asPre ? 'pre' : 'p');
      addHighlightedText(text, content, terms);
      entry.append(text);
    } else if (message.has_attachments) {
      const attachment = document.createElement('p');
      attachment.className = 'muted';
      attachment.textContent = '包含附件，附件内容未导入';
      entry.append(attachment);
    }
    transcript.append(entry);
    index += 1;
  }
  target.append(transcript);
}

function card(item, terms = [], isNeighbor = false) {
  const article = document.createElement('article');
  article.className = isNeighbor ? 'neighbor' : 'card';
  const heading = document.createElement(isNeighbor ? 'strong' : 'h2');
  heading.textContent = item.title || `${item.record_type === 'inbox' ? '收件箱条目' : '记忆'} #${item.id}`;
  article.append(heading);

  const date = document.createElement('div');
  date.className = 'muted';
  date.textContent = item.created_at;
  article.append(date);

  const excerpt = document.createElement(isNeighbor ? 'div' : 'p');
  const chatMessages = item.conversation_messages;
  let matchingMessageIndex = -1;
  if (!isNeighbor && isConversation(item) && Array.isArray(chatMessages) && chatMessages.length) {
    matchingMessageIndex = chatMessages.findIndex(message =>
      terms.some(term => String(message.content || '').toLocaleLowerCase().includes(term.toLocaleLowerCase()))
    );
    if (matchingMessageIndex < 0) matchingMessageIndex = 0;
    appendTranscript(article, [chatMessages[matchingMessageIndex]], terms);
  } else {
    addHighlightedText(excerpt, item.snippet, isNeighbor ? [] : terms);
    article.append(excerpt);
  }
  if (isNeighbor) return article;

  const metadata = document.createElement('div');
  metadata.className = 'meta';
  for (const tag of item.tags || []) {
    const label = document.createElement('a');
    label.className = 'pill';
    label.href = '/?' + new URLSearchParams({ tag });
    label.textContent = `#${tag}`;
    metadata.append(label);
  }
  for (const person of item.people || []) {
    const page = document.createElement('a');
    page.className = 'pill';
    page.href = '/people?' + new URLSearchParams({ name: person });
    page.textContent = `人物：${person}`;
    metadata.append(page);
  }
  const linkedProjects = item.projects || (item.project ? [item.project] : []);
  for (const project of linkedProjects) {
    metadata.append(linkedFilter('项目', project, 'project'));
    metadata.append(profileLink('项目', project, 'project'));
  }
  const recordType = document.createElement('span');
  recordType.className = 'pill';
  recordType.textContent = recordTypeLabel(item.record_type);
  metadata.append(recordType);
  if (item.record_type === 'bookmark') {
    for (const folder of item.bookmark_folders || (item.bookmark_folder ? [item.bookmark_folder] : [])) {
      if (folder) metadata.append(linkedFilter('文件夹', folder, 'folder'));
    }
  }
  article.append(metadata);

  if (Number.isSafeInteger(Number(item.id)) && Number(item.id) > 0) {
    const choice = document.createElement('label');
    choice.className = 'bundle-choice';
    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.dataset.bundleId = String(item.id);
    checkbox.checked = selectedMemories.has(Number(item.id));
    checkbox.addEventListener('change', () => {
      const id = Number(item.id);
      if (checkbox.checked) {
        if (!selectedMemories.has(id)) selectedMemories.set(id, { title: item.title || '', exportNote: '' });
      } else {
        selectedMemories.delete(id);
      }
      renderBundleSelection();
      checkbox.checked = selectedMemories.has(id);
    });
    choice.append(checkbox, document.createTextNode('选择记忆'));
    article.append(choice);
  }

  const actions = document.createElement('p');
  const sourceLink = document.createElement('a');
  const sourceHref = item.source_action?.href || `/records/${item.id}`;
  sourceLink.href = isConversation(item) && matchingMessageIndex >= 0
    ? (sourceHref.includes('#') ? sourceHref : `${sourceHref}#message-${matchingMessageIndex}`)
    : sourceHref;
  sourceLink.textContent = isConversation(item) ? '打开完整对话并定位命中消息' : '打开来源记录';
  actions.append(sourceLink);
  if (item.source_context_action?.href) {
    const sourceContextLink = document.createElement('a');
    sourceContextLink.href = item.source_context_action.href;
    sourceContextLink.textContent = ` · ${item.source_context_action.label || '查看同源记录'}`;
    actions.append(sourceContextLink);
  }
  const addToProject = document.createElement('a');
  addToProject.href = `/project-packs?add=${encodeURIComponent(item.id)}`;
  addToProject.textContent = ' · 加入项目资料包';
  actions.append(addToProject);
  const knowledgeLink = document.createElement('a');
  knowledgeLink.href = `/records/${item.id}#knowledge-links`;
  knowledgeLink.textContent = ' · 查看知识脉络';
  actions.append(knowledgeLink);
  if (item.record_type === 'note') {
    const duplicateLink = document.createElement('a');
    const query = item.title || String(item.snippet || '').trim().split(/\s+/).slice(0, 8).join(' ');
    duplicateLink.href = '/duplicates?' + new URLSearchParams({ q: query });
    duplicateLink.textContent = ' · 查找相似记忆';
    actions.append(duplicateLink);
  }
  if (item.source_url && /^https?:\/\//i.test(item.source_url)) {
    const originalLink = document.createElement('a');
    originalLink.href = item.source_url;
    originalLink.target = '_blank';
    originalLink.rel = 'noopener noreferrer';
    originalLink.textContent = item.record_type === 'bookmark' ? ' · 打开原网页' : ' · 打开原始来源';
    actions.append(originalLink);
  }
  article.append(actions);

  if (item.neighbors?.length) {
    const nearbyLabel = document.createElement('p');
    nearbyLabel.className = 'muted';
    nearbyLabel.textContent = '相关事件';
    article.append(nearbyLabel);
    for (const event of item.neighbors) article.append(card(event, [], true));
  }
  return article;
}

async function search(event) {
  event?.preventDefault();
  const parameters = new URLSearchParams();
  for (const [key, value] of new FormData(form)) {
    if (key === 'tag') {
      for (const tag of String(value).split(',')) {
        if (tag.trim()) parameters.append('tag', tag.trim());
      }
    } else if (value) {
      parameters.set(key, value);
    }
  }
  parameters.set('timeline', '1');
  results.replaceChildren();
  status.textContent = '正在搜索…';
  try {
    const response = await fetch('/api/search?' + parameters);
    const timeline = await response.json();
    if (!response.ok) throw Error(timeline.error || '搜索失败');
    if (!timeline.groups.length) {
      status.textContent = '没有找到记忆。';
      return;
    }
    status.textContent = `${timeline.count} 条结果，分布在 ${timeline.groups.length} 个日期`;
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

async function showBookmarkResults(rawIds) {
  const ids = [...new Set(String(rawIds || '').split(',').map(value => Number(value.trim())))]
    .filter(id => Number.isSafeInteger(id) && id > 0);
  results.replaceChildren();
  status.textContent = '正在打开导入结果…';
  if (!ids.length) {
    status.textContent = '没有可显示的书签记忆。';
    return;
  }
  try {
    const records = await Promise.all(ids.map(async id => {
      const response = await fetch(`/api/records/${id}`);
      const record = await response.json();
      if (!response.ok) throw Error(record.error || '无法打开书签记忆');
      record.source_action ||= { label: '打开来源记录', href: `/records/${id}` };
      return record;
    }));
    const section = document.createElement('section');
    const heading = document.createElement('h2');
    heading.textContent = '本次导入的书签';
    section.append(heading);
    for (const record of records) section.append(card(record, []));
    results.append(section);
    const summary = initial.has('added')
      ? `导入完成：新增 ${initial.get('added')} 条，合并 ${initial.get('merged')} 条，跳过已有 ${initial.get('skipped_existing')} 条。`
      : '';
    status.textContent = `${summary}显示 ${records.length} 条书签记忆（含已有）。`;
    if (location.hash === '#status') status.scrollIntoView();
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
if (location.pathname === '/' && initial.has('bookmark_ids')) showBookmarkResults(initial.get('bookmark_ids'));
else if (location.pathname === '/' && initial.toString()) search();

const collectionList = document.querySelector('#smart-collection-list');
const collectionActions = document.querySelector('.collection-actions');
const collectionName = document.querySelector('#collection-name');
const collectionRenameName = document.querySelector('#collection-rename-name');
const collectionSaveStatus = document.querySelector('#collection-save-status');
const collectionEdit = document.querySelector('#collection-edit');
const collectionSavedFilters = document.querySelector('#collection-saved-filters');
const collectionDraftFilters = document.querySelector('#collection-draft-filters');
const collectionEditStatus = document.querySelector('#collection-edit-status');
let activeCollection = null;

function filtersFromForm() {
  const values = new FormData(form);
  return {
    q: String(values.get('q') || '').trim(),
    tag: String(values.get('tag') || '').split(',').map(tag => tag.trim()).filter(Boolean),
    source: String(values.get('source') || '').trim(),
    person: String(values.get('person') || '').trim(),
    project: String(values.get('project') || '').trim(),
    folder: String(values.get('folder') || '').trim(),
    after: String(values.get('after') || '').trim(),
    before: String(values.get('before') || '').trim(),
  };
}

function describeFilters(filters) {
  const values = [];
  if (filters.q) values.push(`关键词：${filters.q}`);
  if (filters.tag?.length) values.push(`标签：${filters.tag.join('、')}`);
  if (filters.source) values.push(`来源：${filters.source}`);
  if (filters.person) values.push(`人物：${filters.person}`);
  if (filters.project) values.push(`项目：${filters.project}`);
  if (filters.folder) values.push(`文件夹：${filters.folder}`);
  if (filters.after) values.push(`开始日期：${filters.after}`);
  if (filters.before) values.push(`结束日期：${filters.before}`);
  return values.length ? values.join(' · ') : '未设置筛选条件';
}

function refreshCollectionDraft() {
  if (collectionEdit.hidden) return;
  collectionDraftFilters.textContent = `当前页面筛选：${describeFilters(filtersFromForm())}`;
}

async function requestCollection(path, options = {}) {
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw Error(value.error || '智能集合操作失败');
  return value;
}

async function loadCollectionList() {
  try {
    const collections = await requestCollection('/api/smart-collections');
    collectionList.replaceChildren();
    if (!collections.length) {
      const empty = document.createElement('p');
      empty.className = 'muted';
      empty.textContent = '还没有保存的集合。';
      collectionList.append(empty);
      return;
    }
    for (const collection of collections) {
      const link = document.createElement('a');
      link.href = `/collections/${collection.id}`;
      link.textContent = collection.name;
      collectionList.append(link);
    }
  } catch (error) {
    collectionList.textContent = error.message;
  }
}

function fillSearchForm(filters) {
  form.elements.namedItem('q').value = filters.q || '';
  form.elements.namedItem('tag').value = (filters.tag || filters.tags || []).join(', ');
  for (const field of ['person', 'project', 'folder', 'source', 'after', 'before']) {
    form.elements.namedItem(field).value = filters[field] || '';
  }
}

async function openCollectionFromPath() {
  const match = location.pathname.match(/^\/collections\/(\d+)$/);
  if (!match) return false;
  collectionActions.hidden = true;
  try {
    activeCollection = await requestCollection(`/api/smart-collections/${match[1]}`);
    collectionEdit.hidden = false;
    collectionName.value = activeCollection.name;
    collectionRenameName.value = activeCollection.name;
    fillSearchForm(activeCollection.filters);
    collectionSavedFilters.textContent = `已保存筛选：${describeFilters(activeCollection.filters)}`;
    refreshCollectionDraft();
    await search();
  } catch (error) {
    collectionEdit.hidden = false;
    collectionEditStatus.textContent = error.message;
  }
  return true;
}

document.querySelector('#save-collection').addEventListener('click', async () => {
  try {
    const collection = await requestCollection('/api/smart-collections', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: collectionName.value, filters: filtersFromForm() }),
    });
    collectionSaveStatus.textContent = `已保存“${collection.name}”。`;
    await loadCollectionList();
  } catch (error) {
    collectionSaveStatus.textContent = error.message;
  }
});

document.querySelector('#update-collection').addEventListener('click', async () => {
  if (!activeCollection) return;
  try {
    activeCollection = await requestCollection(`/api/smart-collections/${activeCollection.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ filters: filtersFromForm() }),
    });
    collectionSavedFilters.textContent = `已保存筛选：${describeFilters(activeCollection.filters)}`;
    collectionEditStatus.textContent = '已更新集合筛选条件。';
    await loadCollectionList();
  } catch (error) {
    collectionEditStatus.textContent = error.message;
  }
});

document.querySelector('#rename-collection').addEventListener('click', async () => {
  if (!activeCollection) return;
  try {
    activeCollection = await requestCollection(`/api/smart-collections/${activeCollection.id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: collectionRenameName.value }),
    });
    collectionEditStatus.textContent = `已将集合重命名为“${activeCollection.name}”。`;
    document.querySelector('h1').textContent = `智能集合：${activeCollection.name}`;
    await loadCollectionList();
  } catch (error) {
    collectionEditStatus.textContent = error.message;
  }
});

document.querySelector('#delete-collection').addEventListener('click', async () => {
  if (!activeCollection) return;
  try {
    await requestCollection(`/api/smart-collections/${activeCollection.id}`, { method: 'DELETE' });
    location.href = '/';
  } catch (error) {
    collectionEditStatus.textContent = error.message;
  }
});

form.addEventListener('input', refreshCollectionDraft);
void loadCollectionList();
void openCollectionFromPath();

const bookmarkFile = document.querySelector('#bookmark-file');
const bookmarkPreviewButton = document.querySelector('#bookmark-preview-button');
const bookmarkImportButton = document.querySelector('#bookmark-import-button');
const bookmarkStatus = document.querySelector('#bookmark-status');
const bookmarkPreview = document.querySelector('#bookmark-preview');
const bookmarkTags = document.querySelector('#bookmark-tags');
let pendingBookmarkHtml = '';
let bookmarkSelection = 0;
let bookmarkPreviewValue = null;
let selectedBookmarkIndices = new Set();
const bookmarkSkipExisting = document.querySelector('#bookmark-skip-existing');

function updateBookmarkImportButton() {
  const count = selectedBookmarkIndices.size;
  bookmarkImportButton.disabled = !pendingBookmarkHtml || !count;
  if (!pendingBookmarkHtml || !bookmarkPreviewValue.valid_count) return;
  const existing = [...selectedBookmarkIndices].filter(index => bookmarkPreviewValue.items[index].existing).length;
  const action = bookmarkSkipExisting.checked ? '跳过' : '合并';
  bookmarkStatus.textContent = count
    ? `已选 ${count} 条，预计${action}已有 ${existing} 条。请核对标题和文件夹后确认导入。`
    : '未选择书签，请勾选文件夹或条目。';
}

bookmarkSkipExisting.addEventListener('change', updateBookmarkImportButton);

bookmarkFile.addEventListener('change', () => {
  bookmarkSelection += 1;
  pendingBookmarkHtml = '';
  bookmarkPreviewValue = null;
  selectedBookmarkIndices = new Set();
  bookmarkImportButton.disabled = true;
  bookmarkPreview.replaceChildren();
  bookmarkStatus.textContent = bookmarkFile.files[0] ? '文件已更换，请重新预览。' : '';
});

function renderBookmarkPreview(value) {
  bookmarkPreview.replaceChildren();
  bookmarkPreviewValue = value;
  const folderTree = { name: '', path: '', children: new Map(), indices: [], directIndices: [] };
  const folderPaths = new Set();
  for (const [index, bookmark] of value.items.entries()) {
    let branch = folderTree;
    const path = [];
    branch.indices.push(index);
    for (const folder of bookmark.folders) {
      path.push(folder);
      const folderPath = path.join('/');
      folderPaths.add(folderPath);
      if (!branch.children.has(folder)) {
        const child = { name: folder, path: folderPath, children: new Map(), indices: [], directIndices: [] };
        branch.children.set(folder, child);
      }
      branch = branch.children.get(folder);
      branch.indices.push(index);
    }
    branch.directIndices.push(index);
  }
  const summary = document.createElement('p');
  const existingCount = value.items.filter(item => item.existing).length;
  summary.textContent = `共 ${value.count} 条书签，其中 ${value.valid_count} 条有效、${value.invalid_url_count} 条网址无效；涉及 ${folderPaths.size} 个文件夹、${value.unique_url_count} 个不同网址；${value.duplicate_url_group_count} 组重复网址，多出 ${value.duplicate_bookmark_count} 条重复收藏；已存在 ${existingCount} 个相同链接。`;
  bookmarkPreview.append(summary);
  const folderHeading = document.createElement('h3');
  folderHeading.textContent = '选择文件夹和书签';
  const choices = [];
  function bindChoice(checkbox, indices) {
    checkbox.disabled = !indices.length;
    choices.push({ checkbox, indices });
    checkbox.addEventListener('change', () => {
      for (const index of indices) {
        if (checkbox.checked) selectedBookmarkIndices.add(index);
        else selectedBookmarkIndices.delete(index);
      }
      refreshChoices();
    });
  }
  function refreshChoices() {
    for (const { checkbox, indices } of choices) {
      const count = indices.filter(index => selectedBookmarkIndices.has(index)).length;
      checkbox.checked = count > 0 && count === indices.length;
      checkbox.indeterminate = count > 0 && count < indices.length;
    }
    updateBookmarkImportButton();
  }
  function renderFolder(branch, isRoot = false) {
    const list = document.createElement('ul');
    for (const [index, bookmark] of branch.directIndices.map(index => [index, value.items[index]])) {
      const item = document.createElement('li');
      const choice = document.createElement('label');
      choice.className = 'bookmark-choice';
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.dataset.bookmarkIndex = String(index);
      bindChoice(checkbox, bookmark.valid ? [index] : []);
      const description = document.createElement('span');
      description.textContent = `${bookmark.title || bookmark.url} — ${bookmark.folder_path || '未分类'} — ${bookmark.url}${bookmark.valid ? '' : '（无效网址）'}${bookmark.existing ? '（已存在）' : ''}`;
      choice.append(checkbox, description);
      item.append(choice);
      list.append(item);
    }
    for (const child of branch.children.values()) {
      const item = document.createElement('li');
      const choice = document.createElement('label');
      choice.className = 'bookmark-choice bookmark-folder';
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.dataset.folderPath = child.path;
      bindChoice(checkbox, child.indices.filter(index => value.items[index].valid));
      const name = document.createElement('span');
      name.textContent = child.name;
      choice.append(checkbox, name);
      item.append(choice);
      if (child.children.size || child.directIndices.length) item.append(renderFolder(child));
      list.append(item);
    }
    if (isRoot && !branch.directIndices.length && !branch.children.size) {
      const item = document.createElement('li');
      item.textContent = '没有书签条目。';
      list.append(item);
    }
    return list;
  }
  bookmarkPreview.append(folderHeading, renderFolder(folderTree, true));
  refreshChoices();
}

async function bookmarkRequest(path, payload) {
  const response = await fetch(path, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const value = await response.json();
  if (!response.ok) throw Error(value.error || '书签导入失败');
  return value;
}

bookmarkPreviewButton.addEventListener('click', async () => {
  const file = bookmarkFile.files[0];
  if (!file) { bookmarkStatus.textContent = '请先选择浏览器导出的书签 HTML 文件。'; return; }
  const selection = bookmarkSelection;
  pendingBookmarkHtml = '';
  bookmarkPreview.replaceChildren();
  bookmarkStatus.textContent = '正在读取并预览书签…';
  bookmarkImportButton.disabled = true;
  bookmarkPreviewButton.disabled = true;
  try {
    const html = await file.text();
    if (selection !== bookmarkSelection) return;
    const preview = await bookmarkRequest('/api/bookmarks/preview', { html });
    if (selection !== bookmarkSelection) return;
    pendingBookmarkHtml = html;
    selectedBookmarkIndices = new Set(preview.items.flatMap((item, index) => item.valid ? [index] : []));
    renderBookmarkPreview(preview);
    if (!preview.valid_count) bookmarkStatus.textContent = '没有可导入的 HTTP 或 HTTPS 书签，请确认这是浏览器导出的 Netscape 书签 HTML 文件。';
  } catch (error) {
    if (selection === bookmarkSelection) bookmarkStatus.textContent = error.message;
  } finally {
    bookmarkPreviewButton.disabled = false;
  }
});

bookmarkImportButton.addEventListener('click', async () => {
  if (!pendingBookmarkHtml || !selectedBookmarkIndices.size) return;
  const controls = document.querySelector('#bookmark-import');
  controls.inert = true;
  bookmarkImportButton.disabled = true;
  bookmarkStatus.textContent = '正在导入书签…';
  try {
    const result = await bookmarkRequest('/api/bookmarks/import', {
      html: pendingBookmarkHtml,
      selected_indices: [...selectedBookmarkIndices],
      skip_existing: bookmarkSkipExisting.checked,
      tags: bookmarkTags.value.split(',').map(value => value.trim()).filter(Boolean),
    });
    pendingBookmarkHtml = '';
    const query = new URLSearchParams({
      bookmark_ids: result.ids.join(','),
      added: result.added,
      merged: result.existing - result.skipped_existing,
      skipped_existing: result.skipped_existing,
    });
    window.location.assign(`/?${query}#status`);
  } catch (error) {
    bookmarkImportButton.disabled = false;
    bookmarkStatus.textContent = error.message;
  } finally {
    controls.inert = false;
  }
});

const recordMatch = location.pathname.match(/^\/records\/(\d+)$/);
const profileMatch = location.pathname.match(/^\/profiles\/(person|project)\/(.+)$/);
if (profileMatch) {
  const kind = profileMatch[1];
  const name = decodeURIComponent(profileMatch[2]);
  form.remove();
  fetch('/api/profiles?' + new URLSearchParams({ name, kind }))
    .then(async response => {
      const profile = await response.json();
      if (!response.ok) throw Error(profile.error || '未找到资料页');
      status.textContent = `${profile.kind === 'person' ? '人物' : '项目'}资料页`;
      const heading = document.createElement('h1');
      heading.textContent = profile.name;
      results.append(heading);
      if (profile.aliases?.length) {
        const aliases = document.createElement('p');
        aliases.className = 'muted';
        aliases.textContent = `别名：${profile.aliases.join('、')}`;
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
      const related = [...(profile.related_people || []).map(value => `人物：${value}`),
                       ...(profile.related_projects || []).map(value => `项目：${value}`)];
      if (related.length) {
        const context = document.createElement('p');
        context.className = 'muted';
        context.textContent = related.join(' · ');
        results.append(context);
      }
      const timeline = document.createElement('section');
      const timelineHeading = document.createElement('h2');
      timelineHeading.textContent = '时间线';
      timeline.append(timelineHeading);
      for (const memory of profile.facts || profile.memories || []) {
        const article = document.createElement('article');
        const title = document.createElement('h3');
        title.textContent = memory.title || `记忆 #${memory.id}`;
        const date = document.createElement('div');
        date.className = 'muted';
        date.textContent = memory.created_at;
        const content = document.createElement('pre');
        content.textContent = memory.content;
        article.append(title, date, content);
        if (memory.pinned) {
          const pinned = document.createElement('span');
          pinned.className = 'pill';
          pinned.textContent = '已置顶';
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
          link.textContent = '打开来源记录';
          article.append(document.createTextNode(' '), link);
        }
        if (memory.source_url && /^https?:\/\//i.test(memory.source_url)) {
          const link = document.createElement('a');
          link.href = memory.source_url;
          link.rel = 'noreferrer';
          link.textContent = '打开原始来源';
          article.append(document.createTextNode(' · '), link);
        }
        timeline.append(article);
      }
      results.append(timeline);

      const edit = document.createElement('details');
      const summaryLabel = document.createElement('summary');
      summaryLabel.textContent = '更正资料信息';
      const editForm = document.createElement('form');
      editForm.innerHTML = '<label>显示名称<input name="display_name"></label>' +
        '<label>摘要<textarea name="summary"></textarea></label>' +
        '<label>别名，使用逗号分隔<input name="aliases"></label>' +
        '<label>置顶记忆编号，使用逗号分隔<input name="pinned"></label>' +
        '<label>隐藏记忆编号，使用逗号分隔<input name="hidden"></label>' +
        '<button>保存资料</button>';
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
          if (!saved.ok) throw Error(payload.error || '无法保存资料');
          location.reload();
        } catch (error) {
          status.textContent = error.message;
        }
      });
      edit.append(summaryLabel, editForm);
      results.append(edit);
      const exportLink = document.createElement('a');
      exportLink.href = '/api/profiles/export?' + new URLSearchParams({ name, kind, format: 'markdown' });
      exportLink.textContent = '下载 Markdown 简报';
      results.append(exportLink);
    })
    .catch(error => { status.textContent = error.message; });
} else if (recordMatch) {
  const requestedReturn = new URLSearchParams(location.search).get('return_to');
  let returnPath = '';
  let returnLabel = '';
  if (requestedReturn) {
    try {
      const destination = new URL(requestedReturn, location.origin);
      if (destination.origin === location.origin && ['/timeline', '/on-this-day'].includes(destination.pathname)) {
        returnPath = destination.pathname + destination.search + destination.hash;
        returnLabel = destination.pathname === '/timeline' ? '返回时间线' : '返回往年今日';
      }
    } catch { /* Ignore malformed return destinations. */ }
  }
  fetch('/api/records/' + recordMatch[1])
    .then(response => response.json())
    .then(record => {
      form.remove();
      if (record.error) {
        status.textContent = record.error;
        return;
      }
      const article = document.createElement('article');
      const heading = document.createElement('h2');
      heading.textContent = record.title || `记忆 #${record.id}`;
      const metadata = document.createElement('p');
      metadata.className = 'muted';
      const conversation = isConversation(record);
      if (conversation) {
        status.textContent = '对话详情';
        metadata.textContent = [
          record.source_conversation_id ? `会话标识：${record.source_conversation_id}` : '',
          record.source_conversation_branch ? `所选分支：${record.source_conversation_branch}` : '',
          record.created_at ? `导入时间：${record.created_at}` : '',
        ].filter(Boolean).join(' · ');
        article.append(heading, metadata);
        if (Array.isArray(record.conversation_messages)) {
          appendTranscript(article, record.conversation_messages, [], true, true);
          if (location.hash) {
            document.getElementById(decodeURIComponent(location.hash.slice(1)))?.scrollIntoView();
          }
        } else {
          const content = document.createElement('pre');
          content.textContent = record.content;
          article.append(content);
        }
      } else if (record.record_type === 'bookmark') {
        status.textContent = '网页书签详情';
        const folders = record.bookmark_folders || (record.bookmark_folder ? [record.bookmark_folder] : []);
        const folderLabels = folders.map(folder => folder || '未分类');
        const otherTitles = (record.bookmark_titles || []).filter(title => title !== record.title);
        metadata.textContent = [
          folderLabels.length ? `文件夹：${folderLabels.join('、')}` : '未分类',
          otherTitles.length ? `其他标题：${otherTitles.join('、')}` : '',
          record.created_at,
        ]
          .filter(Boolean).join(' · ');
        const open = document.createElement('a');
        open.textContent = '打开原网页';
        if (/^https?:\/\//i.test(record.source_url || '')) {
          open.href = record.source_url;
          open.target = '_blank';
          open.rel = 'noopener noreferrer';
        } else {
          open.removeAttribute('href');
          open.setAttribute('aria-disabled', 'true');
        }
        article.append(heading, metadata, open);
        const noteForm = document.createElement('form');
        noteForm.innerHTML = '<label>个人备注<textarea name="note" placeholder="补充这条网页书签的个人备注"></textarea></label>' +
          '<button>保存备注</button>';
        noteForm.elements.note.value = record.bookmark_note || '';
        noteForm.addEventListener('submit', async event => {
          event.preventDefault();
          try {
            const response = await fetch(`/api/records/${record.id}/bookmark-note`, {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ note: noteForm.elements.note.value }),
            });
            const updated = await response.json();
            if (!response.ok) throw Error(updated.error || '无法保存书签备注');
            record.bookmark_note = updated.bookmark_note;
            status.textContent = '书签备注已保存。';
          } catch (error) { status.textContent = error.message; }
        });
        article.append(noteForm);
      } else {
          status.textContent = '来源记录';
          metadata.textContent = [
            record.created_at,
            record.occurrence_date ? `发生日期：${record.occurrence_date}` : '',
            recordTypeLabel(record.record_type),
            ...(record.projects || (record.project ? [record.project] : [])).map(project => `项目：${project}`),
            ...(record.people || []).map(person => `人物：${person}`),
          ].filter(Boolean).join(' · ');
          const content = document.createElement('pre');
          content.textContent = record.content;
          article.append(heading, metadata, content);
          if (typeof record.source_url === 'string' && /^\/voice-audio\/[0-9a-f]{32}\.(?:aac|flac|m4a|mp3|ogg|wav|webm)$/.test(record.source_url)) {
            const audio = document.createElement('audio');
            audio.controls = true;
            audio.preload = 'metadata';
            audio.src = record.source_url;
            const audioLabel = document.createElement('p');
            audioLabel.textContent = '原始语音';
            article.append(audioLabel, audio);
          }
          if (Array.isArray(record.merged_sources) && record.merged_sources.length) {
            const mergedSection = document.createElement('section');
            const mergedHeading = document.createElement('h3');
            mergedHeading.textContent = '合并前的原文与来源';
            mergedSection.append(mergedHeading);
            for (const source of record.merged_sources) {
              const sourceArticle = document.createElement('article');
              const sourceHeading = document.createElement('h4');
              sourceHeading.textContent = source.title || `记忆 #${source.id}`;
              const sourceMetadata = document.createElement('p');
              sourceMetadata.className = 'muted';
              sourceMetadata.textContent = [
                source.created_at ? `记录时间：${source.created_at}` : '',
                source.source_file ? `来源文件：${source.source_file}` : '',
                source.source_conversation_id ? `会话：${source.source_conversation_id}` : '',
                source.source_conversation_branch ? `分支：${source.source_conversation_branch}` : '',
                source.source_url ? `来源网址：${source.source_url}` : '',
              ].filter(Boolean).join(' · ') || '未记录外部来源';
              const sourceContent = document.createElement('pre');
              sourceContent.textContent = source.content || '';
              sourceArticle.append(sourceHeading, sourceMetadata, sourceContent);
              if (/^https?:\/\//i.test(source.source_url || '')) {
                const sourceLink = document.createElement('a');
                sourceLink.href = source.source_url;
                sourceLink.target = '_blank';
                sourceLink.rel = 'noopener noreferrer';
                sourceLink.textContent = '打开原始来源';
                sourceArticle.append(sourceLink);
              }
              mergedSection.append(sourceArticle);
            }
            article.append(mergedSection);
          }
        }
      const mapActions = document.createElement('p');
      const mapLink = document.createElement('a');
      mapLink.href = `/memory-map?kind=memory&id=${encodeURIComponent(record.id)}`;
      mapLink.textContent = '打开记忆关系图';
      mapActions.append(mapLink);
      article.insertBefore(mapActions, article.children[1] || null);
      if (returnPath) {
        const returnActions = document.createElement('p');
        const returnLink = document.createElement('a');
        returnLink.href = returnPath;
        returnLink.textContent = returnLabel;
        returnActions.append(returnLink);
        article.insertBefore(returnActions, article.firstChild);
      }
      if (record.record_type === 'note' && !conversation) {
        const duplicateFilters = new URLSearchParams();
        if (record.title) duplicateFilters.set('q', record.title);
        if (record.tags?.length) duplicateFilters.set('tag', record.tags[0]);
        const duplicateReview = document.createElement('p');
        const duplicateLink = document.createElement('a');
        duplicateLink.href = '/duplicates' + (duplicateFilters.size ? `?${duplicateFilters}` : '');
        duplicateLink.textContent = '审阅相似记忆';
        duplicateReview.append(duplicateLink);
        article.append(duplicateReview);
      }
      results.append(article);
      {
        const peopleSection = document.createElement('section');
        const peopleHeading = document.createElement('h3');
        peopleHeading.textContent = '相关人物';
        const peopleStatus = document.createElement('p');
        peopleStatus.className = 'muted';
        peopleStatus.setAttribute('aria-live', 'polite');
        const peopleList = document.createElement('div');
        const personForm = document.createElement('form');
        const suggestions = document.createElement('datalist');
        suggestions.id = `people-suggestions-${record.id}`;
        personForm.innerHTML = '<label>添加人物<input name="name" required placeholder="输入姓名或选择已有联系人"></label>' +
          '<button>关联人物</button>';
        personForm.elements.name.setAttribute('list', suggestions.id);
        peopleSection.append(peopleHeading, peopleStatus, peopleList, personForm, suggestions);
        results.append(peopleSection);

        const linkedPeople = new Map();
        const personApi = async (path, payload) => {
          const response = await fetch(path, payload === undefined ? {} : {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          const value = await response.json();
          if (!response.ok) throw Error(value.error || '人物关联操作失败');
          return value;
        };
        const personNames = person => [person.name, person.display_name, ...(person.aliases || [])]
          .filter(Boolean).map(value => value.trim().toLocaleLowerCase());
        const renderPeople = () => {
          peopleList.replaceChildren();
          for (const person of linkedPeople.values()) {
            const item = document.createElement('p');
            item.className = 'meta';
            const link = document.createElement('a');
            link.href = `/people/${person.id}`;
            link.className = 'pill';
            link.textContent = person.display_name || person.name;
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'secondary';
            remove.textContent = '移除';
            remove.addEventListener('click', async () => {
              remove.disabled = true;
              try {
                await personApi(`/api/people/${person.id}/unlink`, { memory_id: Number(record.id) });
                linkedPeople.delete(Number(person.id));
                renderPeople();
                peopleStatus.textContent = '已移除人物关联。';
              } catch (error) {
                remove.disabled = false;
                peopleStatus.textContent = error.message;
              }
            });
            item.append(link, remove);
            peopleList.append(item);
          }
          if (!linkedPeople.size) {
            const empty = document.createElement('p');
            empty.className = 'muted';
            empty.textContent = '尚未关联人物。';
            peopleList.append(empty);
          }
        };
        const loadLinkedPeople = async () => {
          const names = [...new Set((record.people || []).filter(Boolean))];
          const candidates = await Promise.all(names.map(async name => {
            try {
              const found = await personApi('/api/people?' + new URLSearchParams({ q: name }));
              return found.filter(person => personNames(person).includes(name.trim().toLocaleLowerCase()));
            } catch (_) {
              return [];
            }
          }));
          const unique = new Map(candidates.flat().map(person => [Number(person.id), person]));
          const details = await Promise.all([...unique.values()].map(async person => {
            try {
              return await personApi(`/api/people/${person.id}`);
            } catch (_) {
              return null;
            }
          }));
          for (const person of details.filter(Boolean)) {
            if (person.linked_memories.some(memory => Number(memory.id) === Number(record.id))) {
              linkedPeople.set(Number(person.id), person);
            }
          }
          renderPeople();
        };
        let lookupTimer;
        let lookupSequence = 0;
        personForm.elements.name.addEventListener('input', () => {
          clearTimeout(lookupTimer);
          const query = personForm.elements.name.value.trim();
          suggestions.replaceChildren();
          if (!query) return;
          const sequence = ++lookupSequence;
          lookupTimer = setTimeout(async () => {
            try {
              const people = await personApi('/api/people?' + new URLSearchParams({ q: query }));
              if (sequence !== lookupSequence || query !== personForm.elements.name.value.trim()) return;
              for (const person of people) {
                const option = document.createElement('option');
                option.value = person.display_name || person.name;
                option.label = person.display_name === person.name
                  ? person.name : `${person.display_name}（${person.name}）`;
                suggestions.append(option);
              }
            } catch (_) {
              suggestions.replaceChildren();
            }
          }, 120);
        });
        personForm.addEventListener('submit', async event => {
          event.preventDefault();
          const name = personForm.elements.name.value.trim();
          if (!name) return;
          const button = personForm.querySelector('button');
          button.disabled = true;
          try {
            const people = await personApi('/api/people?' + new URLSearchParams({ q: name }));
            const exact = people.filter(person => personNames(person).includes(name.toLocaleLowerCase()));
            if (exact.length > 1) throw Error('找到多个匹配人物，请从建议中选择。');
            const person = exact[0] || await personApi('/api/people', { name });
            await personApi(`/api/people/${person.id}/link`, { memory_id: Number(record.id) });
            const detail = await personApi(`/api/people/${person.id}`);
            linkedPeople.set(Number(person.id), detail);
            renderPeople();
            personForm.reset();
            suggestions.replaceChildren();
            peopleStatus.textContent = '人物关联已保存。';
          } catch (error) {
            peopleStatus.textContent = error.message;
          } finally {
            button.disabled = false;
          }
        });
        renderPeople();
        loadLinkedPeople().catch(error => { peopleStatus.textContent = error.message; });
      }
      {
        const relatedSection = document.createElement('section');
        relatedSection.id = 'related-memories';
        const relatedHeading = document.createElement('h3');
        relatedHeading.textContent = '相关记忆';
        const relatedStatus = document.createElement('p');
        relatedStatus.className = 'muted';
        relatedStatus.setAttribute('aria-live', 'polite');
        const relatedList = document.createElement('div');
        relatedSection.append(relatedHeading, relatedStatus, relatedList);
        results.append(relatedSection);

        function renderRelatedMemory(memory) {
          const item = document.createElement('article');
          const title = document.createElement('h4');
          title.textContent = memory.title || `记忆 #${memory.id}`;
          const date = document.createElement('p');
          date.className = 'muted';
          date.textContent = String(memory.created_at || '').slice(0, 10);
          const summary = document.createElement('p');
          summary.textContent = memory.match_summary || '';
          const tags = document.createElement('p');
          tags.className = 'meta';
          for (const value of memory.tags || []) {
            const tag = document.createElement('span');
            tag.className = 'pill';
            tag.textContent = `#${value}`;
            tags.append(tag);
          }
          const open = document.createElement('a');
          open.href = `/records/${memory.id}`;
          open.textContent = '打开原记忆';
          const hide = document.createElement('button');
          hide.type = 'button';
          hide.className = 'secondary';
          hide.textContent = '隐藏推荐';
          hide.addEventListener('click', async () => {
            hide.disabled = true;
            try {
              const response = await fetch(
                `/api/records/${record.id}/related-memories/${memory.id}`,
                { method: 'DELETE' },
              );
              const value = await response.json();
              if (!response.ok) throw Error(value.error || '无法隐藏这条推荐');
              item.remove();
              relatedStatus.textContent = relatedList.childElementCount
                ? '已隐藏这条推荐。'
                : '已隐藏这条推荐，暂时没有其他相关记忆。';
            } catch (error) {
              hide.disabled = false;
              relatedStatus.textContent = error.message;
            }
          });
          item.append(title, date, summary);
          if (tags.childElementCount) item.append(tags);
          item.append(open, document.createTextNode(' · '), hide);
          return item;
        }

        fetch(`/api/records/${record.id}/related-memories`)
          .then(async response => {
            const value = await response.json();
            if (!response.ok) throw Error(value.error || '无法加载相关记忆');
            return value;
          })
          .then(value => {
            const related = value.results || [];
            for (const memory of related) relatedList.append(renderRelatedMemory(memory));
            relatedStatus.textContent = related.length
              ? `找到 ${related.length} 条相关记忆。`
              : '暂时没有找到相关记忆。';
          })
          .catch(error => { relatedStatus.textContent = error.message; });
      }
      if (record.record_type === 'note') {
        const duplicateActions = document.createElement('p');
        const duplicateLink = document.createElement('a');
        const query = record.title || String(record.content || '').trim().split(/\s+/).slice(0, 8).join(' ');
        duplicateLink.href = '/duplicates?' + new URLSearchParams({ q: query });
        duplicateLink.textContent = '查找相似记忆';
        duplicateActions.append(duplicateLink);
        for (const tag of record.tags || []) {
          const tagLink = document.createElement('a');
          tagLink.className = 'pill';
          tagLink.style.marginLeft = '.4rem';
          tagLink.href = '/duplicates?' + new URLSearchParams({ tag });
          tagLink.textContent = `#${tag}`;
          duplicateActions.append(tagLink);
        }
        results.append(duplicateActions);
      }
      const knowledgeSection = document.createElement('section');
      knowledgeSection.id = 'knowledge-links';
      const knowledgeHeading = document.createElement('h3');
      knowledgeHeading.textContent = '知识脉络';
      const knowledgeStatus = document.createElement('p');
      knowledgeStatus.className = 'muted';
      const knowledgeList = document.createElement('div');
      knowledgeSection.append(knowledgeHeading, knowledgeStatus, knowledgeList);
      results.append(knowledgeSection);
      if (location.hash === '#knowledge-links') {
        requestAnimationFrame(() => knowledgeSection.scrollIntoView());
      }

      function relationRequest(path, method, payload) {
        return fetch(path, {
          method,
          headers: { 'Content-Type': 'application/json' },
          body: payload ? JSON.stringify(payload) : undefined,
        }).then(async response => {
          const value = await response.json();
          if (!response.ok) throw Error(value.error || '关联操作失败');
          return value;
        });
      }

      function renderRelation(relation) {
        const item = document.createElement('article');
        const title = document.createElement('p');
        const link = document.createElement('a');
        link.href = `/records/${relation.related_id}#knowledge-links`;
        link.textContent = relation.title || `记忆 #${relation.related_id}`;
        title.append(link);
        title.append(document.createTextNode(' · 打开关联记忆'));
        const explanation = document.createElement('p');
        explanation.className = 'muted';
        explanation.textContent = relation.description
          ? `关联说明：${relation.description}`
          : '暂无关联说明。';
        const editForm = document.createElement('form');
        editForm.innerHTML = '<label>关联说明<textarea name="description" maxlength="300" placeholder="说明这两条记忆如何关联"></textarea></label>' +
          '<button>保存说明</button>';
        editForm.elements.description.value = relation.description || '';
        editForm.addEventListener('submit', async event => {
          event.preventDefault();
          knowledgeStatus.textContent = '正在保存说明…';
          try {
            await relationRequest(`/api/records/${record.id}/knowledge-links/${relation.related_id}`, 'PATCH', {
              description: editForm.elements.description.value,
            });
            knowledgeStatus.textContent = '关联说明已保存。';
            await loadKnowledgeLinks();
          } catch (error) { knowledgeStatus.textContent = error.message; }
        });
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'secondary';
        remove.textContent = '移除关联';
        remove.addEventListener('click', async () => {
          try {
            await relationRequest(`/api/records/${record.id}/knowledge-links/${relation.related_id}`, 'DELETE');
            knowledgeStatus.textContent = '关联已移除。';
            await loadKnowledgeLinks();
          } catch (error) { knowledgeStatus.textContent = error.message; }
        });
        item.append(title, explanation, editForm, remove);
        return item;
      }

      async function loadKnowledgeLinks() {
        try {
          const response = await relationRequest(`/api/records/${record.id}/knowledge-links`, 'GET');
          const relations = response.links || [];
          knowledgeList.replaceChildren();
          let count = 0;
          for (const relation of relations) {
            knowledgeList.append(renderRelation(relation));
            count += 1;
          }
          const statusLine = document.createElement('p');
          statusLine.className = 'muted';
          statusLine.textContent = count ? `共 ${count} 条关联记忆。` : '还没有关联记忆。';
          knowledgeList.append(statusLine);
        } catch (error) {
          knowledgeStatus.textContent = error.message;
        }
      }

      const relationSearch = document.createElement('form');
      relationSearch.innerHTML = '<label>搜索要关联的记忆<input name="query" placeholder="输入标题或关键词" required></label>' +
        '<button type="submit">搜索记忆</button>' +
        '<label>选择记忆<select name="target_id"><option value="">先搜索记忆…</option></select></label>' +
        '<label>关联说明（可选）<textarea name="description" maxlength="300" placeholder="例如：这条资料支持上面的决定"></textarea></label>' +
        '<button>关联</button>';
      relationSearch.addEventListener('submit', async event => {
        event.preventDefault();
        if (event.submitter === relationSearch.querySelector('button[type="submit"]')) {
          const select = relationSearch.elements.target_id;
          select.replaceChildren(new Option('正在搜索…', ''));
          try {
            const values = await relationRequest('/api/search?' + new URLSearchParams({
              q: relationSearch.elements.query.value,
              limit: '50',
            }), 'GET');
            const matches = (values.results || []).filter(value => Number(value.id) !== Number(record.id));
            select.replaceChildren(new Option(matches.length ? '请选择一条记忆…' : '没有可关联的结果', ''));
            for (const match of matches) {
              const option = document.createElement('option');
              option.value = match.id;
              option.textContent = `#${match.id} ${match.title || '无标题'} — ${match.snippet || ''}`;
              select.append(option);
            }
            knowledgeStatus.textContent = matches.length ? `找到 ${matches.length} 条记忆，请选择后添加关联。` : '没有找到其他可关联记忆。';
          } catch (error) { knowledgeStatus.textContent = error.message; }
          return;
        }
        const targetId = Number(relationSearch.elements.target_id.value);
        if (!targetId) {
          knowledgeStatus.textContent = '请先搜索并选择一条记忆。';
          return;
        }
        try {
          await relationRequest(`/api/records/${record.id}/knowledge-links`, 'POST', {
            related_id: targetId,
            description: relationSearch.elements.description.value,
          });
          relationSearch.elements.description.value = '';
          knowledgeStatus.textContent = '关联已添加。';
          await loadKnowledgeLinks();
        } catch (error) { knowledgeStatus.textContent = error.message; }
      });
      knowledgeSection.append(relationSearch);
      loadKnowledgeLinks();

      const projectPackAction = document.createElement('p');
      const projectPackLink = document.createElement('a');
      projectPackLink.href = `/project-packs?add=${encodeURIComponent(record.id)}`;
      projectPackLink.textContent = '加入项目资料包';
      projectPackAction.append(projectPackLink);
      results.append(projectPackAction);

      const queueSection = document.createElement('section');
      const queueHeading = document.createElement('h3');
      queueHeading.textContent = '待读清单';
      const queueSummary = document.createElement('p');
      queueSummary.className = 'muted';
      const queueStatus = document.createElement('p');
      queueStatus.className = 'muted';
      queueSection.append(queueHeading, queueSummary, queueStatus);
      results.append(queueSection);

      function renderQueueItem(item) {
        const labels = { todo: '待读', reading: '阅读中', done: '已读' };
        queueSummary.textContent = `${labels[item.status] || item.status} · 阅读进度 ${item.progress ?? 0}%`;
        const progressBar = document.createElement('progress');
        progressBar.max = 100;
        progressBar.value = item.progress ?? 0;
        progressBar.setAttribute('aria-label', '阅读进度');
        progressBar.style.width = '100%';
        queueSection.replaceChildren(queueHeading, queueSummary, progressBar, queueStatus);
        const editForm = document.createElement('form');
        editForm.innerHTML = '<label>阅读状态<select name="status"><option value="todo">待读</option>' +
          '<option value="reading">阅读中</option><option value="done">已读</option></select></label>' +
          '<label>阅读进度（0–100%）<input name="progress" type="number" min="0" max="100" step="1"></label>' +
          '<label>个人短评<textarea name="review" placeholder="记录阅读后的想法"></textarea></label>' +
          '<button>保存清单进度</button>';
        editForm.elements.status.value = item.status;
        editForm.elements.progress.value = item.progress ?? 0;
        editForm.elements.review.value = item.review || '';
        let progressChanged = false;
        editForm.elements.progress.addEventListener('input', () => { progressChanged = true; });
        editForm.addEventListener('submit', async event => {
          event.preventDefault();
          queueStatus.textContent = '正在保存…';
          try {
            const response = await fetch(`/api/reading-queue/${record.id}`, {
              method: 'PATCH', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                status: editForm.elements.status.value,
                ...(progressChanged ? { progress: Number(editForm.elements.progress.value) } : {}),
                review: editForm.elements.review.value,
              }),
            });
            const updated = await response.json();
            if (!response.ok) throw Error(updated.error || '无法保存阅读进度');
            renderQueueItem(updated);
            queueStatus.textContent = '阅读进度已保存。';
          } catch (error) { queueStatus.textContent = error.message; }
        });
        queueSection.append(editForm);
      }

      fetch(`/api/reading-queue/${record.id}`).then(async response => {
        const item = await response.json();
        if (response.ok) {
          renderQueueItem(item);
          return;
        }
        if (response.status !== 404) throw Error(item.error || '无法读取待读清单');
        queueSummary.textContent = '此资料尚未加入待读清单。';
        const addButton = document.createElement('button');
        addButton.textContent = '加入待读清单';
        addButton.addEventListener('click', async () => {
          addButton.disabled = true;
          try {
            const added = await fetch('/api/reading-queue', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ memory_id: Number(record.id) }),
            });
            const item = await added.json();
            if (!added.ok) throw Error(item.error || '无法加入待读清单');
            renderQueueItem(item);
            queueStatus.textContent = '已加入待读清单。';
          } catch (error) {
            queueStatus.textContent = error.message;
            addButton.disabled = false;
          }
        });
        queueSection.append(addButton);
      }).catch(error => { queueStatus.textContent = error.message; });

      const cardsSection = document.createElement('section');
      const cardsHeading = document.createElement('h3');
      cardsHeading.textContent = '复习卡';
      const cardsRule = document.createElement('p');
      cardsRule.className = 'muted';
      cardsRule.textContent = '固定间隔：选择“记住了”后，复习间隔依次为 1、3、7、14、30 天，之后每隔 30 天；' +
        '选择“再看一次”会重置进度并安排在次日复习。新卡会在创建当天进入今日队列，' +
        '暂停的卡片不会进入到期队列。';
      const cardsStatus = document.createElement('p');
      cardsStatus.className = 'muted';
      const createForm = document.createElement('form');
      createForm.innerHTML = '<label>问题<input name="question" required placeholder="写下要回忆的问题"></label>' +
        '<label>答案<textarea name="answer" required placeholder="记忆摘录会作为答案"></textarea></label>' +
        '<div class="pack-actions"><button type="button" class="secondary" name="selection">填入所选内容</button>' +
        '<button>创建复习卡</button></div>';
      const createStatus = document.createElement('p');
      createStatus.className = 'muted';
      let selectedExcerpt = '';
      createForm.elements.selection.addEventListener('mousedown', event => event.preventDefault());
      createForm.elements.selection.addEventListener('click', () => {
        const selected = String(window.getSelection() || '').trim();
        if (selected) {
          selectedExcerpt = selected;
          createForm.elements.answer.value = selected;
          createStatus.textContent = '已将所选内容填入答案。';
        } else {
          selectedExcerpt = '';
          createStatus.textContent = '请先选中记忆正文中的一段内容。';
        }
      });
      createForm.addEventListener('submit', async event => {
        event.preventDefault();
        const answer = createForm.elements.answer.value.trim();
        try {
          const response = await fetch('/api/review-cards', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              note_id: record.id, excerpt: selectedExcerpt || answer,
              question: createForm.elements.question.value,
              answer,
            }),
          });
          const result = await response.json();
          if (!response.ok) throw Error(result.error || '无法创建复习卡');
          createForm.reset();
          selectedExcerpt = '';
          createStatus.textContent = '复习卡已创建，来源已关联到这条记忆。';
          await loadRecordCards();
        } catch (error) {
          createStatus.textContent = error.message;
        }
      });
      const cardsList = document.createElement('div');
      cardsSection.append(cardsHeading, cardsRule, cardsStatus, createForm, createStatus, cardsList);
      results.append(cardsSection);

      function renderRecordCard(card) {
        const item = document.createElement('article');
        const source = document.createElement('a');
        source.href = `/records/${card.note_id}`;
        source.textContent = '打开来源记忆';
        const excerpt = document.createElement('p');
        excerpt.className = 'muted';
        excerpt.textContent = `摘录：${card.excerpt} · 下次复习：${card.due_on}`;
        const editForm = document.createElement('form');
        editForm.innerHTML = '<label>问题<input name="question" required></label>' +
          '<label>答案<textarea name="answer" required></textarea></label>' +
          '<button>保存修改</button>';
        editForm.elements.question.value = card.question;
        editForm.elements.answer.value = card.answer;
        editForm.addEventListener('submit', async event => {
          event.preventDefault();
          try {
            const response = await fetch(`/api/review-cards/${card.id}`, {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ question: editForm.elements.question.value, answer: editForm.elements.answer.value }),
            });
            const value = await response.json();
            if (!response.ok) throw Error(value.error || '无法保存复习卡');
            createStatus.textContent = '复习卡已更新。';
            await loadRecordCards();
          } catch (error) { createStatus.textContent = error.message; }
        });
        const actions = document.createElement('div');
        actions.className = 'pack-actions';
        const pause = document.createElement('button');
        pause.type = 'button';
        pause.className = 'secondary';
        pause.textContent = card.paused ? '恢复复习' : '暂停复习';
        pause.addEventListener('click', async () => {
          try {
            await cardRequest(`/api/review-cards/${card.id}/pause`, { paused: !card.paused });
            await loadRecordCards();
          } catch (error) {
            createStatus.textContent = error.message;
          }
        });
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'secondary';
        remove.textContent = '删除卡片';
        remove.addEventListener('click', async () => {
          if (!confirm('删除这张复习卡？')) return;
          try {
            const response = await fetch(`/api/review-cards/${card.id}`, { method: 'DELETE' });
            const value = await response.json();
            if (!response.ok) throw Error(value.error || '无法删除复习卡');
            await loadRecordCards();
          } catch (error) { createStatus.textContent = error.message; }
        });
        actions.append(pause, remove);
        item.append(source, excerpt, editForm, actions);
        return item;
      }

      async function cardRequest(path, payload) {
        try {
          const response = await fetch(path, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(payload),
          });
          const value = await response.json();
          if (!response.ok) throw Error(value.error || '复习卡操作失败');
          return value;
        } catch (error) {
          createStatus.textContent = error.message;
          throw error;
        }
      }

      async function loadRecordCards() {
        try {
          const response = await fetch(`/api/review-cards?note_id=${record.id}`);
          const cards = await response.json();
          if (!response.ok) throw Error(cards.error || '无法读取复习卡');
          cardsList.replaceChildren(...cards.map(renderRecordCard));
          cardsStatus.textContent = cards.length ? `已创建 ${cards.length} 张卡片` : '尚无复习卡';
        } catch (error) { cardsStatus.textContent = error.message; }
      }

      loadRecordCards();
      if (conversation) {
        const back = document.createElement('a');
        back.href = '/';
        back.textContent = '← 返回搜索';
        results.append(back);
        return;
      }
      const occurrenceForm = document.createElement('form');
      occurrenceForm.innerHTML = '<label>事件发生日期（可选）<input name="occurrence_date" type="date"></label>' +
        '<button>保存事件日期</button><span class="muted">记录的保存时间不会改变。</span>';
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
          if (!response.ok) throw Error(updated.error || '无法保存事件日期');
          const occurrence = updated.occurrence_date ? `发生日期：${updated.occurrence_date}` : '';
          metadata.textContent = [
            updated.created_at,
            occurrence,
            recordTypeLabel(updated.record_type),
            ...(updated.projects || (updated.project ? [updated.project] : [])).map(project => `项目：${project}`),
            ...(updated.people || []).map(person => `人物：${person}`),
          ].filter(Boolean).join(' · ');
          status.textContent = updated.occurrence_date ? '事件日期已保存。' : '事件日期已清除。';
        } catch (error) {
          status.textContent = error.message;
        }
      });
      results.append(occurrenceForm);
      const back = document.createElement('a');
      back.href = '/';
      back.textContent = '← 返回搜索';
      results.append(back);
    })
    .catch(() => { status.textContent = '无法加载记录'; });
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
let selectedPackMemories = [];
let foundMemories = [];
let activePackId = null;

async function packRequest(path, options = {}) {
  const response = await fetch(path, options);
  const type = response.headers.get('content-type') || '';
  const value = type.includes('json') ? await response.json() : await response.text();
  if (!response.ok) throw Error((value && value.error) || value || '上下文包请求失败');
  return value;
}

function memoryLinks(record) {
  const links = [document.createElement('a')];
  links[0].href = `/records/${record.id}`;
  links[0].textContent = '打开记忆';
  if (record.source_url && /^https?:\/\//i.test(record.source_url)) {
    const original = document.createElement('a');
    original.href = record.source_url;
    original.rel = 'noreferrer';
    original.textContent = '原始来源';
    links.push(original);
  }
  return links;
}

function renderPackMemories() {
  packSelected.replaceChildren();
  selectedPackMemories.forEach((memory, index) => {
    const row = document.createElement('div');
    row.className = 'pack-memory';
    const label = document.createElement('label');
    label.textContent = `${memory.title || `记忆 #${memory.id}`} — ${(memory.content || memory.snippet || '').slice(0, 180)}`;
    const links = document.createElement('span');
    for (const link of memoryLinks(memory)) {
      if (links.childNodes.length) links.append(document.createTextNode(' · '));
      links.append(link);
    }
    const move = (offset) => {
      [selectedPackMemories[index], selectedPackMemories[index + offset]] = [selectedPackMemories[index + offset], selectedPackMemories[index]];
      renderPackMemories(); renderPackSearchResults();
    };
    const up = document.createElement('button');
    up.type = 'button'; up.className = 'secondary'; up.textContent = '↑'; up.title = '上移';
    up.disabled = index === 0; up.addEventListener('click', () => move(-1));
    const down = document.createElement('button');
    down.type = 'button'; down.className = 'secondary'; down.textContent = '↓'; down.title = '下移';
    down.disabled = index === selectedPackMemories.length - 1; down.addEventListener('click', () => move(1));
    const remove = document.createElement('button');
    remove.type = 'button'; remove.className = 'secondary'; remove.textContent = '移除';
    remove.addEventListener('click', () => {
      selectedPackMemories.splice(index, 1); renderPackMemories(); renderPackSearchResults();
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
    checkbox.checked = selectedPackMemories.some(memory => Number(memory.id) === Number(record.id));
    checkbox.setAttribute('aria-label', `添加记忆 ${record.title || record.id}`);
    checkbox.addEventListener('change', () => {
      const index = selectedPackMemories.findIndex(memory => Number(memory.id) === Number(record.id));
      if (checkbox.checked && index < 0) selectedPackMemories.push(record);
      if (!checkbox.checked && index >= 0) selectedPackMemories.splice(index, 1);
      renderPackMemories(); renderPackSearchResults();
    });
    const label = document.createElement('label');
    label.textContent = `${record.title || `记忆 #${record.id}`} — ${record.snippet || record.content || ''}`;
    row.append(checkbox, label, ...memoryLinks(record));
    packSearchResults.append(row);
  }
}

async function searchPackMemories() {
  const query = packSearch.value.trim();
  if (!query) { packStatus.textContent = '请输入短语或关键词来搜索记忆。'; return; }
  packSearchResults.replaceChildren();
  packStatus.textContent = '正在搜索记忆…';
  try {
    const result = await packRequest('/api/search?' + new URLSearchParams({ q: query, limit: '50' }));
    foundMemories = result.results || [];
    renderPackSearchResults();
    packStatus.textContent = `找到 ${foundMemories.length} 条记忆。选择要加入的记忆并调整顺序。`;
  } catch (error) { packStatus.textContent = error.message; }
}

function currentDraft() {
  return {
    name: packName.value.trim(),
    memory_ids: selectedPackMemories.map(memory => memory.id),
    memories: selectedPackMemories,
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
  selectedPackMemories = (pack.memory_ids || []).map(id => memoriesById.get(Number(id))).filter(Boolean);
  renderPackMemories(); renderPackSearchResults();
  packMarkdown.textContent = pack.markdown || '';
  packStatus.textContent = `已打开“${pack.name}”。`;
}

async function refreshPacks(selectedId = null) {
  try {
    const packs = await packRequest('/api/context-packs');
    packSaved.replaceChildren(new Option('选择已保存的上下文包…', ''));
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
  activePackId = null; selectedPackMemories = []; packSaved.value = ''; packName.value = '';
  packTarget.value = 500; packMarkdown.textContent = '';
  for (const field of Object.values(sectionFields)) field.value = '';
  renderPackMemories(); renderPackSearchResults();
  packStatus.textContent = '可以创建新的上下文包。';
});
document.querySelector('#pack-preview-button').addEventListener('click', async () => {
  try {
    const preview = await packRequest('/api/context-packs/preview', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(currentDraft()),
    });
    packMarkdown.textContent = preview.markdown;
    packStatus.textContent = '预览已根据当前编辑内容更新。';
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
    packStatus.textContent = `已保存“${pack.name}”；预览内容与导出的 Markdown 完全一致。`;
  } catch (error) { packStatus.textContent = error.message; }
});
document.querySelector('#pack-copy').addEventListener('click', async () => {
  try {
    if (!packMarkdown.textContent) throw Error('请先预览或保存此上下文包。');
    await navigator.clipboard.writeText(packMarkdown.textContent);
    packStatus.textContent = 'Markdown 已复制到剪贴板。';
  } catch (error) { packStatus.textContent = error.message; }
});
document.querySelector('#pack-download').addEventListener('click', () => {
  if (!packMarkdown.textContent) { packStatus.textContent = '请先预览或保存此上下文包。'; return; }
  const blob = new Blob([packMarkdown.textContent], { type: 'text/markdown;charset=utf-8' });
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  const filename = (packName.value.trim() || 'context-pack').replace(/[^\w-]+/g, '-').replace(/^-|-$/g, '');
  link.download = `${filename || 'context-pack'}.md`;
  link.click(); URL.revokeObjectURL(link.href);
});
refreshPacks();
fetch('/api/review-cards/today').then(response => {
  if (!response.ok) return null;
  return response.json();
}).then(value => {
  if (!value) return;
  const link = document.querySelector('#review-link');
  if (link) link.textContent = `今日复习（${value.due_count}）`;
}).catch(() => {});

async function loadOnThisDayHome() {
  const status = document.querySelector('#on-this-day-home-status');
  const results = document.querySelector('#on-this-day-home-results');
  const more = document.querySelector('#on-this-day-home-more');
  const now = new Date();
  const selectedDate = [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'), String(now.getDate()).padStart(2, '0')].join('-');
  const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || '';
  const parameters = new URLSearchParams({ date: selectedDate, mode: 'day' });
  if (timezone) parameters.set('timezone', timezone);
  more.href = '/on-this-day?' + parameters.toString();
  try {
    const response = await fetch('/api/on-this-day?' + parameters.toString());
    const review = await response.json();
    if (!response.ok) throw Error(review.error || '无法加载往年记忆');
    const items = (review.groups || []).flatMap(group => group.items || []).slice(0, 3);
    results.replaceChildren();
    if (!items.length) {
      status.textContent = '今天还没有找到往年记忆。';
      return;
    }
    status.textContent = `按今天的日期找到 ${review.count} 条往年记忆，先展示 ${items.length} 条。`;
    for (const item of items) {
      const article = document.createElement('article');
      const heading = document.createElement('h3');
      heading.textContent = item.title || `记忆 #${item.id}`;
      const date = document.createElement('p');
      date.className = 'muted';
      date.textContent = `记录日期：${item.effective_date || ''}`;
      const content = document.createElement('p');
      content.textContent = item.snippet || item.content || '';
      article.append(heading, date, content);
      if (item.tags && item.tags.length) {
        const tags = document.createElement('p');
        tags.className = 'muted';
        tags.textContent = item.tags.map(tag => `#${tag}`).join(' ');
        article.append(tags);
      }
      if (typeof item.source_url === 'string' && /^\/voice-audio\/[0-9a-f]{32}\.(?:aac|flac|m4a|mp3|ogg|wav|webm)$/.test(item.source_url)) {
        const audio = document.createElement('audio');
        audio.controls = true;
        audio.preload = 'none';
        audio.src = item.source_url;
        article.append(audio);
      }
      const detail = document.createElement('a');
      detail.href = `/records/${encodeURIComponent(item.id)}?return_to=${encodeURIComponent('/on-this-day?' + parameters.toString())}`;
      detail.textContent = '打开原始记忆';
      article.append(detail);
      results.append(article);
    }
  } catch (error) {
    status.textContent = error.message || '暂时无法加载往年记忆。';
  }
}
loadOnThisDayHome();
</script>
</div>
</div>
</body>
</html>'''

_READING_QUEUE_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>待读清单 · 个人记忆库</title>
<style>
body { font:16px system-ui,sans-serif; color:#20252d; background:#f4f6f8; max-width:900px; margin:2rem auto; padding:0 1rem; }
article,section { background:white; border:1px solid #dce1e6; border-radius:9px; padding:1rem; margin:1rem 0; }
label { display:block; font-size:.9rem; margin:.6rem 0; }
select { display:block; width:100%; box-sizing:border-box; padding:.55rem; border:1px solid #b9c2cc; border-radius:5px; margin-top:.2rem; font:inherit; }
progress { display:block; width:100%; height:.8rem; margin:.5rem 0 1rem; accent-color:#145fc0; }
.muted { color:#65717e; font-size:.9rem; }
.pill { display:inline-block; background:#edf2f7; padding:.2rem .5rem; border-radius:1rem; font-size:.82rem; margin-right:.35rem; }
a { color:#145fc0; }
pre { white-space:pre-wrap; font:inherit; }
</style>
<body>
<h1>待读清单</h1>
<p><a href="/">返回记忆搜索</a></p>
<label>筛选状态<select id="filter"><option value="">全部状态</option><option value="todo">待读</option><option value="reading">阅读中</option><option value="done">已读</option></select></label>
<p id="status" class="muted" aria-live="polite"></p>
<main id="items"></main>
<script>
const filter = document.querySelector('#filter');
const items = document.querySelector('#items');
const status = document.querySelector('#status');
const labels = { todo: '待读', reading: '阅读中', done: '已读' };

async function loadQueue() {
  const query = filter.value ? '?' + new URLSearchParams({ status: filter.value }) : '';
  status.textContent = '正在读取清单…';
  items.replaceChildren();
  try {
    const response = await fetch('/api/reading-queue' + query);
    const values = await response.json();
    if (!response.ok) throw Error(values.error || '无法读取待读清单');
    status.textContent = values.length ? `共 ${values.length} 条资料。` : '清单中还没有资料。';
    for (const item of values) {
      const card = document.createElement('article');
      const title = document.createElement('h2');
      title.textContent = item.title || `记忆 #${item.memory_id}`;
      const metadata = document.createElement('p');
      metadata.className = 'muted';
      metadata.textContent = `${labels[item.status] || item.status} · 阅读进度 ${item.progress ?? 0}%`;
      const progress = document.createElement('progress');
      progress.max = 100;
      progress.value = item.progress ?? 0;
      progress.setAttribute('aria-label', '阅读进度');
      const detail = document.createElement('a');
      detail.href = `/records/${item.memory_id}`;
      detail.textContent = '打开详情并更新';
      card.append(title, metadata, progress);
      if (item.review) {
        const review = document.createElement('p');
        review.textContent = item.review;
        card.append(review);
      }
      if (item.source_url && /^https?:\/\//i.test(item.source_url)) {
        const source = document.createElement('a');
        source.href = item.source_url;
        source.target = '_blank';
        source.rel = 'noopener noreferrer';
        source.textContent = '打开原网页';
        card.append(source, document.createTextNode(' · '));
      }
      card.append(detail);
      items.append(card);
    }
  } catch (error) { status.textContent = error.message; }
}

filter.value = new URLSearchParams(location.search).get('status') || '';
filter.addEventListener('change', loadQueue);
loadQueue();
</script>
</body>
</html>'''

_PROJECT_PACKS_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>项目资料包 · 个人记忆库</title>
<style>
body { font: 16px system-ui,sans-serif; color:#20252d; background:#f4f6f8; max-width:1000px; margin:2rem auto; padding:0 1rem; }
article,section { background:white; border:1px solid #dce1e6; border-radius:9px; padding:1rem; margin:1rem 0; }
label { display:block; font-size:.9rem; margin:.55rem 0; }
input,textarea,select { display:block; width:100%; box-sizing:border-box; padding:.55rem; border:1px solid #b9c2cc; border-radius:5px; margin-top:.2rem; font:inherit; }
textarea { min-height:5rem; }
button { padding:.55rem .8rem; background:#145fc0; color:white; border:0; border-radius:5px; cursor:pointer; }
button.secondary { background:#526171; }
.layout { display:grid; grid-template-columns:repeat(auto-fit,minmax(300px,1fr)); gap:1rem; }
.actions { display:flex; gap:.5rem; flex-wrap:wrap; margin:.75rem 0; }
.muted { color:#65717e; font-size:.9rem; }
.reference { border-left:3px solid #9eb6d0; }
.reference.stale { border-left-color:#d88920; }
pre { white-space:pre-wrap; font:inherit; background:#f7f8fa; padding:.6rem; }
a { color:#145fc0; }
</style>
<body>
<h1>项目资料包</h1>
<p><a href="/">返回记忆搜索</a> · 保存可编辑的项目说明和记忆快照，导出时不会覆盖快照中的原文。</p>
<p id="status" class="muted" aria-live="polite">正在读取资料包…</p>
<div class="layout">
  <section>
    <h2>项目说明</h2>
    <label>打开已保存的项目资料包<select id="saved"><option value="">请选择…</option></select></label>
    <div class="actions"><button id="new" class="secondary" type="button">新建项目资料包</button></div>
    <label>项目名称<input id="name" placeholder="例如：星桥迁移"></label>
    <label>项目简介<textarea id="description" placeholder="一句话说明项目范围"></textarea></label>
    <div class="actions"><button id="create" type="button">创建并打开</button><button id="save" type="button">保存项目说明</button><button id="download" class="secondary" type="button">下载 Markdown ZIP</button></div>
    <label>项目背景<textarea id="background"></textarea></label>
    <label>已做决定<textarea id="decisions"></textarea></label>
    <label>待处理事项<textarea id="next-steps"></textarea></label>
  </section>
  <section>
    <h2>从记忆中添加资料</h2>
    <label>搜索记忆<input id="query" placeholder="输入项目名称或关键词"></label>
    <div class="actions"><button id="search" type="button">搜索记忆</button></div>
    <div id="pending"></div>
    <div id="results"></div>
  </section>
</div>
<section><h2>引用记忆 <span class="muted">使用上下按钮调整导出顺序；移除只会移出资料包，不会删除原记忆。</span></h2><div id="references"></div></section>
<script>
const $ = selector => document.querySelector(selector);
const status = $('#status'), saved = $('#saved'), references = $('#references');
const fields = { name: $('#name'), description: $('#description'), background: $('#background'), decisions: $('#decisions'), next_steps: $('#next-steps') };
let activeId = null, items = [], pendingMemory = null, dirty = false;
for (const field of Object.values(fields)) field.addEventListener('input', () => { dirty = true; });
async function request(path, options = {}) {
  const response = await fetch(path, options);
  const type = response.headers.get('content-type') || '';
  const value = type.includes('json') ? await response.json() : await response.blob();
  if (!response.ok) throw Error(type.includes('json') ? value.error : '请求失败');
  return value;
}
function body(value) { return { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(value) }; }
function appendText(parent, tag, text, className = '') { const node=document.createElement(tag); node.textContent=text || ''; if(className) node.className=className; parent.append(node); return node; }
async function loadPack(id) {
  const pack = await request(`/api/project-packs/${encodeURIComponent(id)}`);
  activeId = pack.id; saved.value = String(pack.id); items = pack.items || [];
  for (const key of Object.keys(fields)) fields[key].value = pack[key] || '';
  dirty = false;
  renderReferences(); status.textContent = `已打开“${pack.name}”。${items.some(item=>item.changed) ? '有引用来源已变化，请检查并主动刷新。' : ''}`;
}
async function loadPacks(preferred = null) {
  const packs = await request('/api/project-packs');
  saved.replaceChildren(new Option('请选择…',''));
  for (const pack of packs) saved.add(new Option(pack.name, pack.id));
  const selected = preferred ?? activeId ?? (packs[0] && packs[0].id);
  if (selected !== null && selected !== undefined) { saved.value=String(selected); await loadPack(selected); }
}
function renderReferences() {
  references.replaceChildren();
  items.forEach((item,index) => {
    const card=document.createElement('article'); card.className=`reference${item.changed ? ' stale' : ''}`;
    appendText(card,'h3',`${index+1}. ${item.title}`);
    appendText(card,'p',`日期：${item.memory_date || '未知'} · 来源：${item.source || '未知'}`,'muted');
    if(item.changed) appendText(card,'p','原始记忆在加入后发生了变化。当前资料包仍保留旧快照；点击“主动刷新”才会更新。','muted');
    const note=document.createElement('label'); note.textContent='用户备注（与原文分开保存）';
    const noteInput=document.createElement('textarea'); noteInput.value=item.note || ''; noteInput.dataset.referenceId=item.id; noteInput.addEventListener('input',()=>{dirty=true;}); note.append(noteInput); card.append(note);
    appendText(card,'h4','原始记忆正文'); appendText(card,'pre',item.content);
    const actions=document.createElement('div'); actions.className='actions';
    const button=(label,fn,disabled=false)=>{const b=document.createElement('button');b.type='button';b.className='secondary';b.textContent=label;b.disabled=disabled;b.addEventListener('click',fn);actions.append(b);};
    button('↑ 上移',async()=>{try{if(!await preserveBeforeLeaving())return;[items[index-1],items[index]]=[items[index],items[index-1]];await saveOrder();}catch(error){status.textContent=error.message;}},index===0);
    button('↓ 下移',async()=>{try{if(!await preserveBeforeLeaving())return;[items[index+1],items[index]]=[items[index],items[index+1]];await saveOrder();}catch(error){status.textContent=error.message;}},index===items.length-1);
    button('主动刷新',async()=>{try{if(!await preserveBeforeLeaving())return;await request(`/api/project-pack-references/${item.id}/refresh`,body({}));await loadPack(activeId);}catch(error){status.textContent=error.message;}});
    button('移除引用',async()=>{try{if(!await preserveBeforeLeaving())return;await request(`/api/project-pack-references/${item.id}`,{method:'DELETE'});await loadPack(activeId);}catch(error){status.textContent=error.message;}});
    card.append(actions); references.append(card);
  });
  if (!items.length) appendText(references,'p','还没有引用记忆。','muted');
}
async function saveOrder() {
  try { await request(`/api/project-packs/${activeId}/order`,body({reference_ids:items.map(item=>item.id)})); await loadPack(activeId); }
  catch(error) { status.textContent=error.message; }
}
async function preserveBeforeLeaving() {
  if (!dirty) return true;
  if (activeId !== null) { await savePackEdits(); return true; }
  return window.confirm('当前尚未创建的项目资料包包含未保存内容。仍要放弃并继续吗？');
}
$('#new').addEventListener('click',async()=>{try{if(!await preserveBeforeLeaving())return;activeId=null;saved.value='';items=[];for(const field of Object.values(fields))field.value='';dirty=false;renderReferences();status.textContent='填写名称后创建项目资料包。';}catch(error){status.textContent=error.message;}});
$('#create').addEventListener('click',async()=>{try{const values=Object.fromEntries(Object.entries(fields).map(([key,field])=>[key,field.value]));const pack=await request('/api/project-packs',body({name:values.name,description:values.description}));await request(`/api/project-packs/${pack.id}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(values)});await loadPacks(pack.id);status.textContent=`已创建“${pack.name}”。`;}catch(error){status.textContent=error.message;}});
async function savePackEdits() {
  if(activeId===null) throw Error('请先打开项目资料包。');
  const packId=activeId;
  await request(`/api/project-packs/${packId}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify(Object.fromEntries(Object.entries(fields).map(([key,field])=>[key,field.value])))});
  for(const input of references.querySelectorAll('textarea[data-reference-id]'))await request(`/api/project-pack-references/${input.dataset.referenceId}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({note:input.value})});
  await loadPack(packId);
}
$('#save').addEventListener('click',async()=>{try{await savePackEdits();status.textContent='项目说明和用户备注已保存。';}catch(error){status.textContent=error.message;}});
saved.addEventListener('change',async()=>{const target=saved.value;if(!target)return;try{if(!await preserveBeforeLeaving()){saved.value=activeId===null?'':String(activeId);return;}await loadPack(target);}catch(error){saved.value=activeId===null?'':String(activeId);status.textContent=error.message;}});
$('#download').addEventListener('click',async()=>{if(activeId===null){status.textContent='请先打开项目资料包。';return;}try{await savePackEdits();const blob=await request(`/api/project-packs/${activeId}/download.zip`);const link=document.createElement('a');link.href=URL.createObjectURL(blob);link.download=`${fields.name.value.trim() || '项目资料包'}.zip`;link.click();URL.revokeObjectURL(link.href);status.textContent='已下载离线 Markdown 资料包。';}catch(error){status.textContent=error.message;}});
async function addMemory(memory) { if(activeId===null){status.textContent='请先打开或创建一个项目资料包，再加入记忆。';return;}try{if(!await preserveBeforeLeaving())return;await request(`/api/project-packs/${activeId}/memories`,body({memory_id:Number(memory.id)}));await loadPack(activeId);status.textContent=`已将“${memory.title || `记忆 #${memory.id}`}”加入资料包。`;}catch(error){status.textContent=error.message;}}
$('#search').addEventListener('click',async()=>{const query=$('#query').value.trim();if(!query){status.textContent='请输入关键词搜索记忆。';return;}try{const data=await request('/api/search?'+new URLSearchParams({q:query,limit:'50'}));const target=$('#results');target.replaceChildren();for(const memory of data.results||[]){const card=document.createElement('article');appendText(card,'strong',memory.title||`记忆 #${memory.id}`);appendText(card,'p',memory.snippet||memory.content||'','muted');const link=document.createElement('a');link.href=`/records/${memory.id}`;link.textContent='打开详情';const add=document.createElement('button');add.type='button';add.textContent='加入当前资料包';add.addEventListener('click',()=>addMemory(memory));card.append(link,document.createTextNode(' · '),add);target.append(card);}status.textContent=`找到 ${(data.results||[]).length} 条记忆。`;}catch(error){status.textContent=error.message;}});
const addId=new URLSearchParams(location.search).get('add');
async function start() {try{await loadPacks();if(addId){const memory=await request(`/api/records/${encodeURIComponent(addId)}`);pendingMemory=memory;const box=$('#pending');box.replaceChildren();appendText(box,'p',`准备加入：${memory.title || `记忆 #${memory.id}`} · ${(memory.content||'').slice(0,180)}`);const add=document.createElement('button');add.type='button';add.textContent='加入当前资料包';add.addEventListener('click',()=>addMemory(pendingMemory));box.append(add);}}catch(error){status.textContent=error.message;}}
start();
</script>
</body>
</html>'''

_REVIEW_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>复习卡片 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 760px; margin: 2rem auto; padding: 0 1rem; }
article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
label { display: block; margin: .7rem 0; }
select { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
button { padding: .6rem .85rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
button.secondary { background: #526171; }
.actions { display: flex; gap: .6rem; flex-wrap: wrap; margin: 1rem 0; }
.muted { color: #65717e; font-size: .9rem; }
.flashcard { perspective: 900px; margin: 1rem 0; }
.flashcard-inner { min-height: 13rem; position: relative; transform-style: preserve-3d; transition: transform .45s ease; }
.flashcard.is-flipped .flashcard-inner { transform: rotateY(180deg); }
.flashcard-face { position: absolute; inset: 0; box-sizing: border-box; padding: 1.25rem; border: 1px solid #dce1e6; border-radius: 9px; background: #fff; backface-visibility: hidden; display: flex; flex-direction: column; justify-content: space-between; overflow-y: auto; }
.flashcard-back { transform: rotateY(180deg); background: #f8fbff; }
.flashcard-face h2, .flashcard-face p { white-space: pre-wrap; overflow-wrap: anywhere; }
.answer { white-space: pre-wrap; overflow-wrap: anywhere; }
.tags { display: flex; gap: .4rem; flex-wrap: wrap; }
.tag { border-radius: 999px; background: #e9f1fb; color: #31577c; padding: .2rem .65rem; font-size: .85rem; }
.source-content { border-left: 3px solid #c8d2dc; padding: .5rem .75rem; white-space: pre-wrap; }
a { color: #145fc0; }
</style>
<body>
<h1>复习卡片</h1>
<p><a href="/">返回记忆库</a></p>
<p class="muted">固定间隔：选择“记住了”后，复习间隔依次为 1、3、7、14、30 天，之后每隔 30 天；
选择“再看一次”会重置进度并安排在次日复习。新卡会在创建当天进入今日队列，
暂停的卡片不会进入到期队列。</p>
<label>复习状态<select id="status-filter" aria-label="按复习状态筛选">
  <option value="due">待复习</option><option value="upcoming">已安排</option>
  <option value="paused">已暂停</option><option value="all">全部卡片</option>
</select></label>
<label>来源标签<select id="tag-filter" aria-label="按来源记忆标签筛选"><option value="">全部标签</option></select></label>
<p id="summary" class="muted">正在读取到期卡片…</p>
<main id="queue"></main>
<script>
const summary = document.querySelector('#summary');
const queue = document.querySelector('#queue');
const statusFilter = document.querySelector('#status-filter');
const tagFilter = document.querySelector('#tag-filter');
let selectedTag = new URLSearchParams(location.search).get('tag') || '';
let cachedStatus = null;
let cachedCards = [];
let availableTags = null;
if (selectedTag) statusFilter.value = 'all';

async function request(path, options = {}) {
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw Error(value.error || '复习请求失败');
  return value;
}

function renderCard(card) {
  const article = document.createElement('article');
  const source = document.createElement('a');
  source.href = `/records/${card.note_id}`;
  source.textContent = `打开来源记忆 #${card.note_id}${card.title ? ` · ${card.title}` : ''}`;
  const tags = document.createElement('p');
  tags.className = 'tags';
  for (const name of card.tags || []) {
    const tag = document.createElement('span');
    tag.className = 'tag';
    tag.textContent = name;
    tags.append(tag);
  }
  const sourceDetails = document.createElement('details');
  const sourceHeading = document.createElement('summary');
  sourceHeading.textContent = '查看来源内容';
  const sourceContent = document.createElement('pre');
  sourceContent.className = 'source-content';
  sourceContent.textContent = card.source_content || card.content || card.excerpt || '暂无来源内容';
  sourceDetails.append(sourceHeading, sourceContent);
  const flashcard = document.createElement('div');
  flashcard.className = 'flashcard';
  const flashcardInner = document.createElement('div');
  flashcardInner.className = 'flashcard-inner';
  const front = document.createElement('section');
  front.className = 'flashcard-face flashcard-front';
  const question = document.createElement('h2');
  question.textContent = card.question;
  const answer = document.createElement('p');
  answer.className = 'answer';
  answer.textContent = card.answer;
  const back = document.createElement('section');
  back.className = 'flashcard-face flashcard-back';
  const answerHeading = document.createElement('h2');
  answerHeading.textContent = '答案';
  const backButton = document.createElement('button');
  backButton.type = 'button';
  backButton.className = 'secondary';
  backButton.textContent = '翻回问题';
  const reveal = document.createElement('button');
  reveal.type = 'button';
  reveal.textContent = '翻面查看答案';
  const actions = document.createElement('div');
  actions.className = 'actions';
  actions.hidden = true;
  const flip = () => {
    const flipped = flashcard.classList.toggle('is-flipped');
    actions.hidden = !flipped;
    for (const button of actions.querySelectorAll('button')) button.disabled = !flipped;
  };
  reveal.addEventListener('click', flip);
  backButton.addEventListener('click', flip);
  front.append(question, reveal);
  back.append(answerHeading, answer, backButton);
  flashcardInner.append(front, back);
  flashcard.append(flashcardInner);
  const due = document.createElement('p');
  due.className = 'muted';
  const now = new Date();
  const today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
  const canReview = !card.paused && card.due_on <= today;
  due.textContent = card.paused ? '状态：已暂停' :
    (canReview ? '状态：待复习' : `状态：已安排 · 下次复习 ${card.due_on}`);
  const excerptDetails = document.createElement('details');
  const sourceSummary = document.createElement('summary');
  sourceSummary.textContent = '查看来源摘录';
  const sourceExcerpt = document.createElement('pre');
  sourceExcerpt.className = 'answer';
  sourceExcerpt.textContent = card.excerpt || '此卡片没有单独摘录，请打开来源记忆查看。';
  excerptDetails.append(sourceSummary, sourceExcerpt);
  if (canReview) {
    for (const [label, remembered, style] of [['记住了', true, ''], ['再看一次', false, 'secondary']]) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = style;
      button.textContent = label;
      button.disabled = true;
      button.addEventListener('click', async () => {
        for (const ratingButton of actions.querySelectorAll('button')) ratingButton.disabled = true;
        try {
          const result = await request(`/api/review-cards/${card.id}/answer`, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ remembered }),
          });
          article.replaceChildren(source, question);
          const next = document.createElement('p');
          next.className = 'muted';
          next.textContent = `${label}。下次出现：${result.card.due_on}`;
          article.append(next);
          cachedStatus = null;
          await loadQueue();
        } catch (error) {
          summary.textContent = error.message;
          for (const ratingButton of actions.querySelectorAll('button')) ratingButton.disabled = false;
        }
      });
      actions.append(button);
    }
  }
  article.append(source, tags, due, flashcard, sourceDetails, excerptDetails, actions);
  return article;
}

async function loadQueue() {
  try {
    const status = statusFilter.value;
    if (availableTags === null) availableTags = await request('/api/review-card-tags');
    if (status !== cachedStatus) {
      cachedCards = await request('/api/review-cards?' + new URLSearchParams({ status }));
      cachedStatus = status;
    }
    const labels = { due: '待复习', upcoming: '已安排', paused: '已暂停', all: '全部' };
    const requestedTag = selectedTag || tagFilter.value;
    tagFilter.replaceChildren(new Option('全部标签', ''));
    for (const name of availableTags) tagFilter.append(new Option(name, name));
    tagFilter.value = availableTags.includes(requestedTag) ? requestedTag : '';
    selectedTag = tagFilter.value;
    const visibleCards = selectedTag
      ? await request('/api/review-cards?' + new URLSearchParams({ status, tag: selectedTag }))
      : cachedCards;
    summary.textContent = `${labels[status]}${selectedTag ? ` · 标签：${selectedTag}` : ''}：${visibleCards.length} 张卡片`;
    queue.replaceChildren();
    if (!visibleCards.length) {
      const empty = document.createElement('p');
      empty.textContent = selectedTag ? '此标签下没有符合条件的卡片。' : status === 'due' ? '今天没有待复习卡片。' : '此状态下没有卡片。';
      queue.append(empty);
    }
    for (const card of visibleCards) queue.append(renderCard(card));
  } catch (error) {
    summary.textContent = error.message;
  }
}

statusFilter.addEventListener('change', loadQueue);
tagFilter.addEventListener('change', () => { selectedTag = tagFilter.value; loadQueue(); });
loadQueue();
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


_WEEKLY_DIGEST_PAGE = r'''
<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>个人知识周报 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 980px; margin: 2rem auto; padding: 0 1rem; }
form, section, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
form { display: grid; grid-template-columns: repeat(auto-fit, minmax(155px, 1fr)); gap: .7rem; align-items: end; }
label { font-size: .9rem; }
input, select, textarea { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
textarea { min-height: 20rem; resize: vertical; line-height: 1.5; }
button { padding: .6rem .8rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; align-self: end; }
button:disabled { opacity: .55; cursor: not-allowed; }
.secondary { background: #526171; }
.actions { display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; }
.muted { color: #65717e; font-size: .9rem; }
.meta { display: flex; gap: .4rem; flex-wrap: wrap; margin: .5rem 0; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
.summary-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 1rem; }
.summary-grid section { margin: 0; padding: .75rem; }
.summary-grid h3 { margin-top: 0; }
.memory-card { display: grid; grid-template-columns: auto 1fr; gap: .8rem; align-items: start; }
.memory-card input { width: auto; margin-top: .35rem; transform: scale(1.2); }
.memory-card h3 { margin: 0; }
.memory-card pre { white-space: pre-wrap; overflow-wrap: anywhere; margin: .5rem 0; font: inherit; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; }
a { color: #145fc0; }
</style>
<body>
<h1>个人知识周报</h1>
<p><a href="/">返回搜索</a> · <a href="/timeline">时间线</a> · <a href="/weekly-review">每周回顾</a></p>
<p class="muted">按周查看新增记忆、重要标签和关联人物。勾选要纳入周报的记忆，编辑内容后保存；周报中的链接可以回到原记忆详情。</p>
<form id="digest-filters">
  <label>开始日期<input name="after" type="date" required></label>
  <label>结束日期<input name="before" type="date" required></label>
  <label>记忆类型<select name="type"><option value="all">全部记忆</option><option value="bookmark">网页收藏</option><option value="note">笔记</option></select></label>
  <label>标签筛选<input name="tag" placeholder="例如：阅读（多个标签用逗号分隔）"></label>
  <button>生成/载入周报</button>
</form>
<p id="digest-status" class="muted" aria-live="polite"></p>
<section id="digest-summary" hidden>
  <h2>本周汇总</h2>
  <p id="digest-count" class="muted"></p>
  <div class="summary-grid">
    <section><h3>重要标签</h3><div id="tag-summary" class="meta"></div></section>
    <section><h3>关联人物</h3><div id="people-summary" class="meta"></div></section>
  </div>
</section>
<section id="entries-section" hidden>
  <h2>新增记忆</h2>
  <p class="muted">勾选后会加入周报。重新生成同一日期范围时，会自动恢复已保存的选择。</p>
  <div id="digest-results"></div>
</section>
<section id="report-editor" hidden>
  <h2>可编辑周报</h2>
  <label>周报标题<input id="report-title" type="text"></label>
  <label>周报内容<textarea id="report-content" spellcheck="false"></textarea></label>
  <div class="actions">
    <button id="save-report" type="button">保存周报</button>
    <button id="download-markdown" class="secondary" type="button">下载 Markdown</button>
  </div>
  <p id="report-status" class="muted" aria-live="polite"></p>
</section>
<script>
const form = document.querySelector('#digest-filters');
const status = document.querySelector('#digest-status');
const summary = document.querySelector('#digest-summary');
const count = document.querySelector('#digest-count');
const tagSummary = document.querySelector('#tag-summary');
const peopleSummary = document.querySelector('#people-summary');
const entriesSection = document.querySelector('#entries-section');
const results = document.querySelector('#digest-results');
const reportEditor = document.querySelector('#report-editor');
const reportTitle = document.querySelector('#report-title');
const reportContent = document.querySelector('#report-content');
const reportStatus = document.querySelector('#report-status');
const saveButton = document.querySelector('#save-report');
const downloadButton = document.querySelector('#download-markdown');
let currentDigest = null;
let selectedIds = new Set();
let contentEdited = false;

function localDate(value) {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}
const today = new Date();
const weekStart = new Date(today);
weekStart.setDate(today.getDate() - ((today.getDay() + 6) % 7));
const weekEnd = new Date(weekStart);
weekEnd.setDate(weekStart.getDate() + 6);
form.elements.after.value = localDate(weekStart);
form.elements.before.value = localDate(weekEnd);
const initialParameters = new URLSearchParams(location.search);
if (initialParameters.get('after')) form.elements.after.value = initialParameters.get('after');
if (initialParameters.get('before')) form.elements.before.value = initialParameters.get('before');
if (['all', 'bookmark', 'note'].includes(initialParameters.get('type'))) form.elements.type.value = initialParameters.get('type');
if (initialParameters.getAll('tag').length) form.elements.tag.value = initialParameters.getAll('tag').join(', ');

function recordTypeLabel(value) {
  return ({ bookmark: '网页收藏', note: '笔记', inbox: '收件箱', conversation: '对话', person: '人物', project: '项目' })[value] || value || '记忆';
}

function digestParameters() {
  const parameters = new URLSearchParams({ all_memory: '1' });
  parameters.set('after', form.elements.after.value);
  parameters.set('before', form.elements.before.value);
  if (form.elements.type.value) parameters.set('type', form.elements.type.value);
  for (const tag of String(form.elements.tag.value || '').split(',').map(value => value.trim()).filter(Boolean)) parameters.append('tag', tag);
  return parameters;
}

function rangeTitle() {
  return `个人知识周报（${form.elements.after.value} 至 ${form.elements.before.value}）`;
}

function renderSummary(values, target, emptyText) {
  target.replaceChildren();
  if (!values.length) {
    const empty = document.createElement('span');
    empty.className = 'muted';
    empty.textContent = emptyText;
    target.append(empty);
    return;
  }
  for (const value of values) {
    const pill = document.createElement('span');
    pill.className = 'pill';
    pill.textContent = `${value.name} × ${value.count}`;
    target.append(pill);
  }
}

function renderEntry(entry) {
  const article = document.createElement('article');
  article.className = 'memory-card';
  const checkbox = document.createElement('input');
  checkbox.type = 'checkbox';
  checkbox.checked = selectedIds.has(Number(entry.id));
  checkbox.setAttribute('aria-label', `选择${entry.title || `记忆 #${entry.id}`}`);
  checkbox.addEventListener('change', () => {
    const id = Number(entry.id);
    if (checkbox.checked) selectedIds.add(id); else selectedIds.delete(id);
    if (!contentEdited) reportContent.value = buildDraft();
  });
  const body = document.createElement('div');
  const title = document.createElement('h3');
  title.textContent = entry.title || `记忆 #${entry.id}`;
  const details = document.createElement('p');
  details.className = 'muted';
  details.textContent = `${recordTypeLabel(entry.record_type)} · ${entry.created_at || ''}`;
  body.append(title, details);
  const sourceUrl = entry.source_url || entry.url;
  if (sourceUrl) {
    const source = document.createElement('a');
    source.href = sourceUrl;
    source.target = '_blank';
    source.rel = 'noopener noreferrer';
    source.textContent = sourceUrl;
    body.append(source);
  }
  const note = entry.record_type === 'bookmark' ? (entry.bookmark_note || '') : (entry.content || '');
  if (note) {
    const noteBlock = document.createElement('pre');
    noteBlock.textContent = note;
    body.append(noteBlock);
  }
  const tags = document.createElement('div');
  tags.className = 'meta';
  for (const value of entry.tags || []) {
    const tag = document.createElement('span');
    tag.className = 'pill';
    tag.textContent = `#${value}`;
    tags.append(tag);
  }
  body.append(tags);
  const link = document.createElement('a');
  link.href = `/records/${entry.id}`;
  link.textContent = '打开原记忆详情';
  body.append(link);
  article.append(checkbox, body);
  return article;
}

function markdownValue(value) {
  return String(value || '').replace(/\r\n/g, '\n').trim();
}

function buildDraft() {
  if (!currentDigest) return '';
  const entries = currentDigest.items.filter(entry => selectedIds.has(Number(entry.id)));
  const lines = [`# ${reportTitle.value.trim() || rangeTitle()}`, '', `时间范围：${currentDigest.after} 至 ${currentDigest.before}`, `共 ${entries.length} 条记忆。`, ''];
  if (currentDigest.tag_summary.length) lines.push(`重要标签：${currentDigest.tag_summary.map(value => `${value.name}（${value.count}）`).join('、')}`, '');
  if (currentDigest.people_summary.length) lines.push(`关联人物：${currentDigest.people_summary.map(value => `${value.name}（${value.count}）`).join('、')}`, '');
  for (const entry of entries) {
    lines.push(`## ${entry.title || `记忆 #${entry.id}`}`, '', `- 日期：${String(entry.created_at || '').slice(0, 10)}`, `- 类型：${recordTypeLabel(entry.record_type)}`, `- 原记忆：[打开记忆详情](/records/${entry.id})`);
    if (entry.tags && entry.tags.length) lines.push(`- 标签：${entry.tags.join('、')}`);
    const sourceUrl = entry.source_url || entry.url;
    if (sourceUrl) lines.push(`- 来源：[打开原始链接](${sourceUrl})`);
    const note = entry.record_type === 'bookmark' ? (entry.bookmark_note || '') : (entry.content || '');
    if (markdownValue(note)) lines.push('', '个人备注：', '', markdownValue(note));
    lines.push('');
  }
  return lines.join('\n');
}

async function readJson(url, options) {
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) throw Error(payload.error || '请求失败');
  return payload;
}

function renderDigest(digest, report) {
  currentDigest = digest;
  summary.hidden = false;
  entriesSection.hidden = false;
  reportEditor.hidden = false;
  count.textContent = `${digest.after} 至 ${digest.before} · 共 ${digest.count || digest.items.length} 条记忆`;
  renderSummary(digest.tag_summary || [], tagSummary, '没有标签');
  renderSummary(digest.people_summary || [], peopleSummary, '没有关联人物');
  selectedIds = report ? new Set((report.memory_ids || []).map(Number)) : new Set(digest.items.map(entry => Number(entry.id)));
  results.replaceChildren();
  if (!digest.items.length) {
    const empty = document.createElement('p');
    empty.className = 'muted';
    empty.textContent = '这个日期范围内没有符合条件的记忆。';
    results.append(empty);
  } else {
    for (const entry of digest.items) results.append(renderEntry(entry));
  }
  reportTitle.value = report?.title || rangeTitle();
  reportContent.value = report ? report.content : buildDraft();
  contentEdited = Boolean(report);
  reportStatus.textContent = report ? `已载入保存于 ${report.updated_at || '此前'} 的周报。` : '这是新周报草稿，编辑后可以保存。';
}

async function loadDigest(event) {
  event?.preventDefault();
  const parameters = digestParameters();
  if (!form.elements.after.value || !form.elements.before.value || form.elements.after.value > form.elements.before.value) {
    status.textContent = '请填写有效的日期范围。';
    return;
  }
  status.textContent = '正在生成并载入周报…';
  reportStatus.textContent = '';
  try {
    const [digest, saved] = await Promise.all([
      readJson('/api/weekly-digest?' + parameters),
      readJson('/api/weekly-reports?' + new URLSearchParams({ after: form.elements.after.value, before: form.elements.before.value })),
    ]);
    renderDigest(digest, saved.report);
    history.replaceState(null, '', '/weekly-digest?' + parameters);
    status.textContent = saved.report ? `找到 ${digest.items.length} 条记忆，已恢复保存的周报。` : `找到 ${digest.items.length} 条记忆。`;
  } catch (error) {
    status.textContent = error.message;
    summary.hidden = true;
    entriesSection.hidden = true;
    reportEditor.hidden = true;
  }
}

form.addEventListener('submit', loadDigest);
reportTitle.addEventListener('input', () => {
  if (!contentEdited) reportContent.value = buildDraft();
});
reportContent.addEventListener('input', () => { contentEdited = true; });
saveButton.addEventListener('click', async () => {
  if (!currentDigest) return;
  saveButton.disabled = true;
  reportStatus.textContent = '正在保存周报…';
  try {
    const report = await readJson('/api/weekly-reports', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        after: currentDigest.after,
        before: currentDigest.before,
        title: reportTitle.value.trim() || rangeTitle(),
        content: reportContent.value,
        memory_ids: [...selectedIds],
      }),
    });
    reportTitle.value = report.title;
    reportContent.value = report.content;
    selectedIds = new Set((report.memory_ids || []).map(Number));
    contentEdited = true;
    reportStatus.textContent = `周报已保存（${report.updated_at || '刚刚'}）。重新生成同一日期范围即可重开。`;
    status.textContent = '周报保存成功。';
  } catch (error) {
    reportStatus.textContent = error.message;
  } finally {
    saveButton.disabled = false;
  }
});
downloadButton.addEventListener('click', () => {
  const content = reportContent.value;
  if (!content) return;
  const blobUrl = URL.createObjectURL(new Blob([content], { type: 'text/markdown;charset=utf-8' }));
  const link = document.createElement('a');
  link.href = blobUrl;
  link.download = `${reportTitle.value.trim() || '个人知识周报'}.md`;
  link.click();
  URL.revokeObjectURL(blobUrl);
  reportStatus.textContent = '周报 Markdown 已下载。';
});

loadDigest();
</script>
</body>
</html>
'''

_DAILY_REVIEW_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>按日回顾 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
form, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
form { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: .7rem; align-items: end; }
label { font-size: .9rem; }
input { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
button { padding: .6rem .8rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
.secondary { background: #526171; }
.controls { display: flex; gap: .5rem; align-items: center; }
.muted { color: #65717e; font-size: .9rem; }
.meta { display: flex; gap: .4rem; flex-wrap: wrap; margin: .5rem 0; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; }
a { color: #145fc0; }
</style>
<body>
<h1>按日回顾</h1>
<p><a href="/">返回搜索</a> · <a href="/weekly-review">每周回顾</a> · <a href="/timeline">时间线</a></p>
<form id="daily-review-filters">
  <div class="controls"><button id="previous-day" class="secondary" type="button" aria-label="前一天">←</button><label>日期<input name="date" type="date" required></label><button id="next-day" class="secondary" type="button" aria-label="后一天">→</button></div>
  <label>搜索当天记忆<input name="q" type="search" placeholder="关键词"></label>
  <button>查看当天记忆</button>
</form>
<p id="daily-review-status" class="muted" aria-live="polite"></p>
<main id="daily-review-results"></main>
<script>
const form = document.querySelector('#daily-review-filters');
const status = document.querySelector('#daily-review-status');
const results = document.querySelector('#daily-review-results');
const dateField = form.elements.date;
const queryField = form.elements.q;

function localDate(value) {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

function shiftDate(days) {
  const selected = new Date(`${dateField.value}T12:00:00`);
  selected.setDate(selected.getDate() + days);
  dateField.value = localDate(selected);
  loadDailyReview();
}

function renderEntry(entry) {
  const article = document.createElement('article');
  const title = document.createElement('h2');
  title.textContent = entry.title || `记忆 #${entry.id}`;
  const date = document.createElement('p');
  date.className = 'muted';
  date.textContent = `${entry.record_type || '记忆'} · ${entry.created_at || ''}`;
  const body = document.createElement('pre');
  body.textContent = entry.bookmark_note || entry.content || entry.snippet || '';
  const tags = document.createElement('div');
  tags.className = 'meta';
  for (const value of entry.tags || []) {
    const tag = document.createElement('span');
    tag.className = 'pill';
    tag.textContent = `#${value}`;
    tags.append(tag);
  }
  const link = document.createElement('a');
  link.href = entry.record_href || `/records/${entry.id}`;
  link.textContent = '打开原记忆详情';
  article.append(title, date, body, tags, link);
  return article;
}

async function loadDailyReview(event) {
  event?.preventDefault();
  const parameters = new URLSearchParams({ date: dateField.value });
  if (queryField.value.trim()) parameters.set('q', queryField.value.trim());
  history.replaceState(null, '', '/daily-review?' + parameters);
  results.replaceChildren();
  status.textContent = '正在加载当天记忆…';
  try {
    const response = await fetch('/api/daily-review?' + parameters);
    const review = await response.json();
    if (!response.ok) throw Error(review.error || '无法加载当天记忆');
    status.textContent = review.count ? `${review.date} · ${review.count} 条记忆` : `${review.date} 没有符合条件的记忆。`;
    for (const entry of review.items || []) results.append(renderEntry(entry));
  } catch (error) {
    status.textContent = error.message;
  }
}

form.addEventListener('submit', loadDailyReview);
document.querySelector('#previous-day').addEventListener('click', () => shiftDate(-1));
document.querySelector('#next-day').addEventListener('click', () => shiftDate(1));
const initial = new URLSearchParams(location.search);
dateField.value = initial.get('date') || localDate(new Date());
queryField.value = initial.get('q') || '';
loadDailyReview();
</script>
</body>
</html>'''


_TODAY_REVIEW_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>今日回顾 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 960px; margin: 2rem auto; padding: 0 1rem; }
article, .review-section { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
.review-section h2 { margin: 0; }
.review-card h3 { margin: 0 0 .4rem; }
.review-card p { white-space: pre-wrap; overflow-wrap: anywhere; }
.muted { color: #65717e; font-size: .9rem; }
.review-edit { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: .7rem; align-items: end; border: 0; padding: 0; margin: 1rem 0 0; }
label { display: block; font-size: .9rem; }
input, textarea { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
textarea { min-height: 3.5rem; }
.review-toggle { display: flex; align-items: center; gap: .45rem; }
.review-toggle input { width: auto; margin: 0; }
button { padding: .6rem .8rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
.meta { display: flex; gap: .4rem; flex-wrap: wrap; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
a { color: #145fc0; }
</style>
<body>
<h1>今日回顾</h1>
<p><a href="/">搜索记忆</a> · <a href="/daily-review">按日回顾</a> · <a href="/inbox">收集箱</a></p>
<p id="today-review-completion" aria-live="polite">正在加载今日回顾…</p>
<p id="today-review-status" class="muted" aria-live="polite"></p>
<main id="today-review-sections"></main>
<script>
const sections = document.querySelector('#today-review-sections');
const completion = document.querySelector('#today-review-completion');
const status = document.querySelector('#today-review-status');
let selectedDate = '';

function renderCard(item) {
  const article = document.createElement('article');
  article.className = 'review-card';
  const title = document.createElement('h3');
  title.textContent = item.title || `记忆 #${item.id}`;
  const metadata = document.createElement('p');
  metadata.className = 'muted';
  metadata.textContent = `${item.record_type || '记忆'} · ${item.created_at || ''}`;
  const body = document.createElement('p');
  body.textContent = item.snippet || item.content || item.bookmark_note || '';
  const details = document.createElement('a');
  details.href = item.record_href || `/records/${item.id}`;
  details.textContent = '打开原记忆详情';

  const form = document.createElement('form');
  form.className = 'review-edit';
  const tagsLabel = document.createElement('label');
  tagsLabel.textContent = '标签（用逗号分隔）';
  const tags = document.createElement('input');
  tags.name = 'tags';
  tags.value = (item.tags || []).join(', ');
  tagsLabel.append(tags);
  const noteLabel = document.createElement('label');
  noteLabel.textContent = '简短备注';
  const note = document.createElement('textarea');
  note.name = 'note';
  note.value = item.review_note || '';
  noteLabel.append(note);
  const reviewedLabel = document.createElement('label');
  reviewedLabel.className = 'review-toggle';
  const reviewed = document.createElement('input');
  reviewed.name = 'reviewed';
  reviewed.type = 'checkbox';
  reviewed.checked = Boolean(item.reviewed);
  reviewedLabel.append(reviewed, document.createTextNode('本次已回顾'));
  const save = document.createElement('button');
  save.textContent = '保存本条';
  form.append(tagsLabel, noteLabel, reviewedLabel, save);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    save.disabled = true;
    status.textContent = '正在保存…';
    const payload = {
      date: selectedDate,
      section_key: item.review_section,
      tags: tags.value.split(',').map(tag => tag.trim()).filter(Boolean),
      note: note.value,
      reviewed: reviewed.checked,
    };
    try {
      const response = await fetch(`/api/daily-review/today/${item.id}`, {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error || '保存失败');
      await loadTodayReview('已保存本条回顾。');
    } catch (error) {
      status.textContent = error.message;
    } finally {
      save.disabled = false;
    }
  });
  article.append(title, metadata, body, details, form);
  return article;
}

function renderSection(section) {
  const region = document.createElement('section');
  region.className = 'review-section';
  const heading = document.createElement('h2');
  heading.textContent = `${section.label}（${section.count}）`;
  region.append(heading);
  const items = section.items || [];
  if (!items.length) {
    const empty = document.createElement('p');
    empty.className = 'muted';
    empty.textContent = '该分组暂无可回顾的记忆。';
    region.append(empty);
  }
  for (const item of items) region.append(renderCard(item));
  return region;
}

async function loadTodayReview(message = '') {
  sections.replaceChildren();
  status.textContent = message || '正在加载今日记忆…';
  try {
    const query = selectedDate ? `?date=${encodeURIComponent(selectedDate)}` : '';
    const response = await fetch('/api/daily-review/today' + query);
    const review = await response.json();
    if (!response.ok) throw Error(review.error || '无法加载今日回顾');
    selectedDate = review.date;
    completion.textContent = `${review.date} · 已完成 ${review.completed_count} / ${review.total_count} 条`;
    if (review.total_count === 0) {
      const empty = document.createElement('p');
      empty.className = 'muted';
      empty.textContent = '目前没有可回顾的记忆。';
      sections.append(empty);
    } else {
      for (const section of review.sections || []) sections.append(renderSection(section));
    }
    status.textContent = message || '补充标签或备注后保存，也可以标记本次已回顾。';
  } catch (error) {
    status.textContent = error.message;
  }
}

const queryDate = new URLSearchParams(location.search).get('date');
if (queryDate) selectedDate = queryDate;
loadTodayReview();
</script>
</body>
</html>'''


_WEEKLY_REVIEW_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>每周回顾 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
form, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
form { display: flex; gap: .7rem; flex-wrap: wrap; align-items: end; }
label { font-size: .9rem; }
input { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
button { padding: .6rem .8rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
.secondary { background: #526171; }
.muted { color: #65717e; font-size: .9rem; }
.meta { display: flex; gap: .4rem; flex-wrap: wrap; margin: .5rem 0; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
.theme { margin-top: 1.5rem; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; font: inherit; }
a { color: #145fc0; }
</style>
<body>
<h1>每周回顾</h1>
<p><a href="/">返回搜索</a> · <a href="/daily-review">按日回顾</a> · <a href="/weekly-digest">知识周报</a></p>
<p class="muted">按标签归纳一周内的记忆，可从每条摘要返回原记录。</p>
<form id="weekly-review-filters">
  <button id="previous-week" class="secondary" type="button">上一周</button>
  <label>周内任意一天<input name="week_start" type="date" required></label>
  <button id="next-week" class="secondary" type="button">下一周</button>
  <button>生成周回顾</button>
</form>
<p><a id="weekly-review-export" href="/api/weekly-review?format=markdown" download="weekly-review.md">下载 Markdown</a></p>
<p id="weekly-review-status" class="muted" aria-live="polite"></p>
<main id="weekly-review-results"></main>
<script>
const form = document.querySelector('#weekly-review-filters');
const status = document.querySelector('#weekly-review-status');
const results = document.querySelector('#weekly-review-results');
const exportLink = document.querySelector('#weekly-review-export');
const weekField = form.elements.week_start;

function localDate(value) {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

function weekStart(value) {
  const selected = new Date(`${value}T12:00:00`);
  const daysSinceMonday = (selected.getDay() + 6) % 7;
  selected.setDate(selected.getDate() - daysSinceMonday);
  return localDate(selected);
}

function moveWeek(amount) {
  const monday = new Date(`${weekStart(weekField.value)}T12:00:00`);
  monday.setDate(monday.getDate() + amount * 7);
  weekField.value = localDate(monday);
  loadWeeklyReview();
}

function renderEntry(entry) {
  const article = document.createElement('article');
  const title = document.createElement('h3');
  title.textContent = entry.title || `记忆 #${entry.id}`;
  const date = document.createElement('p');
  date.className = 'muted';
  date.textContent = `${entry.created_at || ''} · ${entry.record_type || '记忆'}`;
  const body = document.createElement('pre');
  body.textContent = entry.bookmark_note || entry.content || entry.snippet || '';
  const tags = document.createElement('div');
  tags.className = 'meta';
  for (const value of entry.tags || []) {
    const tag = document.createElement('span');
    tag.className = 'pill';
    tag.textContent = `#${value}`;
    tags.append(tag);
  }
  const link = document.createElement('a');
  link.href = entry.record_href || `/records/${entry.id}`;
  link.textContent = '打开原记忆详情';
  article.append(title, date, body, tags, link);
  return article;
}

async function loadWeeklyReview(event) {
  event?.preventDefault();
  const start = weekStart(weekField.value);
  weekField.value = start;
  const parameters = new URLSearchParams({ week_start: start });
  const exportParameters = new URLSearchParams(parameters);
  exportParameters.set('format', 'markdown');
  exportLink.href = '/api/weekly-review?' + exportParameters;
  history.replaceState(null, '', '/weekly-review?' + parameters);
  results.replaceChildren();
  status.textContent = '正在整理本周记忆…';
  try {
    const response = await fetch('/api/weekly-review?' + parameters);
    const review = await response.json();
    if (!response.ok) throw Error(review.error || '无法生成周回顾');
    status.textContent = `${review.after} 至 ${review.before} · ${review.count} 条记忆`;
    for (const group of review.groups || []) {
      const section = document.createElement('section');
      section.className = 'theme';
      const heading = document.createElement('h2');
      heading.textContent = `${group.theme} · ${group.count}`;
      section.append(heading);
      for (const entry of group.items || []) section.append(renderEntry(entry));
      results.append(section);
    }
    if (!review.count) status.textContent = `${review.after} 至 ${review.before} 没有记忆。`;
  } catch (error) {
    status.textContent = error.message;
  }
}

form.addEventListener('submit', loadWeeklyReview);
document.querySelector('#previous-week').addEventListener('click', () => moveWeek(-1));
document.querySelector('#next-week').addEventListener('click', () => moveWeek(1));
const initial = new URLSearchParams(location.search);
const selected = initial.get('week_start') || localDate(new Date());
weekField.value = weekStart(selected);
loadWeeklyReview();
</script>
</body>
</html>'''


_ON_THIS_DAY_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>往年今日 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
section, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
.filters { display: flex; align-items: end; gap: .8rem; flex-wrap: wrap; }
.filters label { display: grid; gap: .25rem; }
input, select, button { font: inherit; padding: .55rem .7rem; border: 1px solid #b9c2cc; border-radius: 5px; }
button { background: #145fc0; color: white; cursor: pointer; }
.tag-filter { min-width: 220px; }
.muted { color: #65717e; font-size: .9rem; }
.year-group { border-left: 3px solid #dce1e6; padding-left: 1rem; margin: 1.4rem 0; }
.memory-meta, .memory-tags { display: flex; gap: .45rem; align-items: center; flex-wrap: wrap; margin: .5rem 0; }
.memory-tags button { padding: .2rem .55rem; background: #edf2f7; color: #334155; border: 0; border-radius: 1rem; font-size: .84rem; }
.memory-tags button.selected { background: #145fc0; color: white; }
.memory-text { white-space: pre-wrap; margin: .6rem 0; }
audio { display: block; width: 100%; margin: .6rem 0; }
a { color: #145fc0; }
</style>
<body>
<p><a href="/">返回个人记忆库</a></p>
<h1>往年今日</h1>
<p class="muted">按记忆的记录日期重新发现过去的想法、照片说明和语音备忘。选择同一天，或查看前后相邻七天。</p>
<section>
  <form id="on-this-day-form" class="filters">
    <label>回顾日期<input id="review-date" name="date" type="date" required></label>
    <label>回顾范围<select id="review-mode" name="mode"><option value="day">往年同月同日</option><option value="week">相邻七天</option></select></label>
    <label class="tag-filter">标签（多个标签用逗号分隔）<input id="review-tags" name="tag" placeholder="例如：旅行, 灵感"></label>
    <button type="submit">查看回忆</button>
  </form>
</section>
<p id="on-this-day-status" class="muted" aria-live="polite"></p>
<main id="on-this-day-results"></main>
<script>
const form = document.querySelector('#on-this-day-form');
const dateField = document.querySelector('#review-date');
const modeField = document.querySelector('#review-mode');
const tagsField = document.querySelector('#review-tags');
const status = document.querySelector('#on-this-day-status');
const results = document.querySelector('#on-this-day-results');
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || '';

function localDate() {
  const now = new Date();
  return [now.getFullYear(), String(now.getMonth() + 1).padStart(2, '0'), String(now.getDate()).padStart(2, '0')].join('-');
}

function selectedTags() {
  return [...new Set(tagsField.value.split(/[，,]/).map(tag => tag.trim()).filter(Boolean))];
}

function parameters() {
  const values = new URLSearchParams({ date: dateField.value, mode: modeField.value });
  if (timezone) values.set('timezone', timezone);
  for (const tag of selectedTags()) values.append('tag', tag);
  return values;
}

function updateUrl(values) {
  history.replaceState(null, '', '/on-this-day?' + values.toString());
}

function toggleTag(tag) {
  const tags = selectedTags();
  const existing = tags.findIndex(value => value.toLocaleLowerCase() === tag.toLocaleLowerCase());
  if (existing >= 0) tags.splice(existing, 1);
  else tags.push(tag);
  tagsField.value = tags.join(', ');
  loadReview();
}

function renderReview(review, values) {
  results.replaceChildren();
  if (!review.count) {
    const empty = document.createElement('section');
    const heading = document.createElement('h2');
    heading.textContent = '这段时间还没有找到往年记忆';
    const message = document.createElement('p');
    message.className = 'muted';
    message.textContent = '尝试切换到相邻七天，或清除部分标签筛选。';
    empty.append(heading, message);
    results.append(empty);
    return;
  }

  for (const group of review.groups || []) {
    const section = document.createElement('section');
    section.className = 'year-group';
    const heading = document.createElement('h2');
    heading.textContent = `${group.year} 年`;
    section.append(heading);
    for (const item of group.items || []) {
      const article = document.createElement('article');
      const title = document.createElement('h3');
      title.textContent = item.title || `记忆 #${item.id}`;
      const metadata = document.createElement('div');
      metadata.className = 'memory-meta muted';
      metadata.textContent = `记录日期：${item.effective_date || ''} · 保存时间：${item.created_at || ''}`;
      const content = document.createElement('p');
      content.className = 'memory-text';
      content.textContent = item.snippet || item.content || '';
      const tags = document.createElement('div');
      tags.className = 'memory-tags';
      for (const tag of item.tags || []) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = `#${tag}`;
        button.classList.toggle('selected', selectedTags().some(value => value.toLocaleLowerCase() === tag.toLocaleLowerCase()));
        button.title = '点击添加或移除此标签筛选';
        button.addEventListener('click', () => toggleTag(tag));
        tags.append(button);
      }
      const detail = document.createElement('a');
      const returnPath = '/on-this-day?' + values.toString();
      detail.href = `/records/${encodeURIComponent(item.id)}?return_to=${encodeURIComponent(returnPath)}`;
      detail.textContent = '打开原始记忆';
      article.append(title, metadata, content, tags);

      if (typeof item.source_url === 'string' && /^\/voice-audio\/[0-9a-f]{32}\.(?:aac|flac|m4a|mp3|ogg|wav|webm)$/.test(item.source_url)) {
        const label = document.createElement('p');
        label.className = 'muted';
        label.textContent = '语音回放';
        const audio = document.createElement('audio');
        audio.controls = true;
        audio.preload = 'metadata';
        audio.src = item.source_url;
        article.append(label, audio);
      }
      if (typeof item.source_url === 'string' && /^https?:\/\//i.test(item.source_url)) {
        const source = document.createElement('a');
        source.href = item.source_url;
        source.target = '_blank';
        source.rel = 'noopener noreferrer';
        source.textContent = '打开原始来源';
        article.append(source, document.createTextNode(' · '));
      }
      article.append(detail);
      section.append(article);
    }
    results.append(section);
  }
}

async function loadReview() {
  if (!dateField.value) return;
  const values = parameters();
  updateUrl(values);
  status.textContent = '正在查找往年记忆…';
  results.replaceChildren();
  try {
    const response = await fetch('/api/on-this-day?' + values);
    const review = await response.json();
    if (!response.ok) throw Error(review.error || '无法加载往年记忆');
    renderReview(review, values);
    status.textContent = `找到 ${review.count} 条记忆 · ${review.mode === 'week' ? '相邻七天' : '同月同日'}`;
  } catch (error) {
    status.textContent = error.message;
  }
}

const initial = new URLSearchParams(location.search);
dateField.value = initial.get('date') || localDate();
modeField.value = initial.get('mode') === 'week' ? 'week' : 'day';
tagsField.value = [...new Set(initial.getAll('tag').flatMap(tag => tag.split(/[，,]/).map(value => value.trim()).filter(Boolean)))].join(', ');
form.addEventListener('submit', event => { event.preventDefault(); loadReview(); });
loadReview();
</script>
</body>
</html>'''


_TIMELINE_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>时间线 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 900px; margin: 2rem auto; padding: 0 1rem; }
form, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
form { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: .7rem; }
.timeline-jumps { display: flex; align-items: end; gap: .7rem; flex-wrap: wrap; }
.timeline-jumps label { min-width: 170px; }
label { font-size: .9rem; }
input, select { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
button { padding: .6rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; align-self: end; }
.timeline-tools { display: flex; align-items: center; gap: .5rem; flex-wrap: wrap; margin: .8rem 0; }
.timeline-tools a { display: inline-block; padding: .45rem .65rem; background: #145fc0; color: white; border-radius: 5px; text-decoration: none; }
.timeline-filters { display: flex; align-items: center; gap: .4rem; flex-wrap: wrap; margin: .5rem 0 1rem; }
.filter-chip { display: inline-flex; align-items: center; gap: .35rem; background: #edf2f7; padding: .2rem .4rem .2rem .6rem; border-radius: 1rem; font-size: .85rem; }
.filter-chip button, .clear-filters { padding: .15rem .4rem; background: #526171; font-size: .8rem; }
.muted { color: #65717e; font-size: .9rem; }
.meta { display: flex; gap: .4rem; flex-wrap: wrap; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
.month { border-left: 3px solid #dce1e6; margin: 1.5rem 0; padding-left: 1rem; }
a { color: #145fc0; }
pre { white-space: pre-wrap; font: inherit; margin-bottom: 0; }
</style>
<body>
<h1>记忆时间线</h1>
<p><a href="/">搜索</a> · <a href="/people">联系人</a> · <a href="/inbox">收件箱</a></p>
<p class="muted">按记录日期或事件发生日期浏览记忆。没有发生日期的记忆会显示在记录日期时间线中。</p>
<form id="timeline-filters">
  <label>关键词<input name="q" placeholder="搜索记忆"></label>
  <label>人物<input name="person" placeholder="输入人物姓名"></label>
  <label>来源<input name="source" placeholder="来源链接或文件"></label>
  <label>标签<input name="tag" placeholder="旅行"></label>
  <label>日期依据<select name="basis"><option value="occurrence">事件发生日期</option><option value="capture">记录日期</option></select></label>
  <label>开始日期<input name="after" type="date"></label>
  <label>结束日期<input name="before" type="date"></label>
  <button>查看时间线</button>
</form>
<div class="timeline-jumps" aria-label="时间线跳转">
  <label>年份和月份<input id="timeline-month" type="month"></label>
  <button id="jump-month" type="button">跳转到月份</button>
  <label>具体日期<input id="timeline-day" type="date"></label>
  <button id="jump-day" type="button">跳转到日期</button>
</div>
<div id="timeline-status" class="muted" aria-live="polite"></div>
<div class="timeline-tools" aria-label="导出时间线">
  <a id="timeline-export-markdown" href="/api/export?format=markdown">导出当前筛选为 Markdown</a>
  <a id="timeline-export-json" href="/api/export?format=json">导出当前筛选为 JSON</a>
</div>
<div id="timeline-active-filters" class="timeline-filters" aria-label="当前筛选条件"></div>
<main id="timeline-results"></main>
<script>
const form = document.querySelector('#timeline-filters');
const status = document.querySelector('#timeline-status');
const results = document.querySelector('#timeline-results');
const activeFilters = document.querySelector('#timeline-active-filters');
const markdownExport = document.querySelector('#timeline-export-markdown');
const jsonExport = document.querySelector('#timeline-export-json');
const monthField = document.querySelector('#timeline-month');
const dayField = document.querySelector('#timeline-day');
let latestTimelineRequest = 0;
let submittedTimelineParameters = new URLSearchParams();

function timelineParameters() {
  const parameters = new URLSearchParams(new FormData(form));
  for (const [key, value] of [...parameters]) if (!value) parameters.delete(key);
  if (monthField.value) parameters.set('month', monthField.value);
  if (dayField.value) parameters.set('day', dayField.value);
  return parameters;
}

function updateTimelineUrl(parameters = timelineParameters()) {
  const query = parameters.toString();
  history.replaceState(null, '', '/timeline' + (query ? '?' + query : ''));
}

function renderActiveFilters(parameters) {
  activeFilters.replaceChildren();
  const filters = [];
  const query = parameters.get('q');
  if (query) filters.push({ key: 'q', value: query, label: `关键词：${query}` });
  const person = parameters.get('person');
  if (person) filters.push({ key: 'person', value: person, label: `人物：${person}` });
  const source = parameters.get('source');
  if (source) filters.push({ key: 'source', value: source, label: `来源：${source}` });
  for (const rawTag of parameters.getAll('tag')) {
    for (const tag of rawTag.split(/[,，]/).map(value => value.trim()).filter(Boolean)) {
      filters.push({ key: 'tag', value: tag, label: `标签：${tag}` });
    }
  }
  const basis = parameters.get('basis');
  if (basis && basis !== 'occurrence') filters.push({ key: 'basis', value: basis, label: `日期依据：${basis === 'occurrence' ? '事件发生日期' : '记录日期'}` });
  for (const key of ['after', 'before']) {
    const value = parameters.get(key);
    if (value) filters.push({ key, value, label: `${key === 'after' ? '开始日期' : '结束日期'}：${value}` });
  }

  for (const filter of filters) {
    const chip = document.createElement('span');
    chip.className = 'filter-chip';
    const label = document.createElement('span');
    label.textContent = filter.label;
    const clear = document.createElement('button');
    clear.type = 'button';
    clear.setAttribute('aria-label', `清除${filter.label}`);
    clear.textContent = '×';
    clear.addEventListener('click', () => clearTimelineFilter(filter));
    chip.append(label, clear);
    activeFilters.append(chip);
  }

  if (filters.length) {
    const clearAll = document.createElement('button');
    clearAll.type = 'button';
    clearAll.className = 'clear-filters';
    clearAll.textContent = '清除全部筛选';
    clearAll.addEventListener('click', () => {
      form.reset();
      monthField.value = '';
      dayField.value = '';
      loadTimeline();
    });
    activeFilters.append(clearAll);
  }
}

function clearTimelineFilter(filter) {
  if (filter.key === 'tag') {
    const remainingTags = submittedTimelineParameters.getAll('tag')
      .flatMap(value => value.split(/[,，]/))
      .map(value => value.trim())
      .filter(value => value && value !== filter.value);
    form.elements.tag.value = remainingTags.join(', ');
  } else if (filter.key === 'basis') {
    form.elements.basis.value = 'occurrence';
  } else {
    form.elements[filter.key].value = '';
  }
  if (filter.key === 'after' || filter.key === 'before') {
    monthField.value = '';
    dayField.value = '';
  }
  loadTimeline();
}

function updateTimelineExports(parameters) {
  const exportParameters = new URLSearchParams();
  for (const key of ['q', 'tag', 'person', 'source', 'after', 'before', 'basis', 'month', 'day']) {
    for (const value of parameters.getAll(key)) {
      if (value) exportParameters.append(key, value);
    }
  }
  exportParameters.set('format', 'markdown');
  markdownExport.href = '/api/export?' + exportParameters.toString();
  exportParameters.set('format', 'json');
  jsonExport.href = '/api/export?' + exportParameters.toString();
}

function appendEntry(group, item, groupDate) {
  const article = document.createElement('article');
  const heading = document.createElement('h3');
  heading.textContent = item.title || `记忆 #${item.id}`;
  const timelineDate = document.createElement('div');
  timelineDate.className = 'muted';
  const effectiveDate = item.effective_date || groupDate;
  const dateLabel = item.timeline_date_source === 'occurrence' ? '事件日期' : '记录日期';
  timelineDate.textContent = `${dateLabel} · ${effectiveDate}`;
  const savedDate = document.createElement('div');
  savedDate.className = 'muted';
  savedDate.textContent = `记录于 ${item.created_at}`;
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
  for (const person of item.people || []) {
    const pill = document.createElement('span');
    pill.className = 'pill';
    pill.textContent = `人物：${person}`;
    metadata.append(pill);
  }
  const open = document.createElement('a');
  open.href = `/records/${item.id}`;
  open.textContent = '打开记忆';
  open.addEventListener('click', () => {
    const state = new URLSearchParams(location.search);
    state.set('scroll', String(Math.round(window.scrollY)));
    const detail = new URL(open.href);
    detail.searchParams.set('return_to', '/timeline?' + state.toString());
    open.href = detail.href;
  });
  article.append(heading, timelineDate, savedDate, text, metadata, open);
  group.append(article);
}

async function loadTimeline({ restoreScroll = false } = {}) {
  const requestId = ++latestTimelineRequest;
  const restoredPosition = restoreScroll
    ? Number(new URLSearchParams(location.search).get('scroll')) || 0
    : 0;
  const parameters = timelineParameters();
  submittedTimelineParameters = new URLSearchParams(parameters);
  updateTimelineUrl();
  updateTimelineExports(submittedTimelineParameters);
  results.replaceChildren();
  status.textContent = '正在加载时间线…';
  try {
    const response = await fetch('/api/timeline?' + parameters);
    const timeline = await response.json();
    if (requestId !== latestTimelineRequest) return;
    if (!response.ok) throw Error(timeline.error || '无法加载时间线');
    renderActiveFilters(submittedTimelineParameters);
    if (!timeline.groups.length) {
      status.textContent = '0 条记忆 · 没有找到符合这些筛选条件的记忆。';
      if (restoreScroll) window.scrollTo(0, restoredPosition);
      return;
    }
    status.textContent = `${timeline.count} 条记忆`;
    let currentMonth = '';
    let monthSection = null;
    for (const group of timeline.groups) {
      const date = new Date(`${group.date}T00:00:00`);
      const month = Number.isNaN(date.valueOf()) ? group.date.slice(0, 7) :
        date.toLocaleDateString('zh-CN', { month: 'long', year: 'numeric' });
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
      dayHeading.textContent = date.toLocaleDateString('zh-CN', {
        weekday: 'long', month: 'long', day: 'numeric', year: 'numeric',
      });
      monthSection.append(dayHeading);
      for (const item of group.results) appendEntry(monthSection, item, group.date);
    }
    if (restoreScroll) window.scrollTo(0, restoredPosition);
  } catch (error) {
    if (requestId === latestTimelineRequest) status.textContent = error.message;
  }
}

form.addEventListener('submit', event => {
  event.preventDefault();
  loadTimeline();
});

document.querySelector('#jump-month').addEventListener('click', () => {
  const [year, month] = monthField.value.split('-').map(Number);
  if (!year || !month) return;
  form.elements.after.value = `${monthField.value}-01`;
  form.elements.before.value = `${monthField.value}-${String(new Date(year, month, 0).getDate()).padStart(2, '0')}`;
  dayField.value = '';
  loadTimeline();
});

document.querySelector('#jump-day').addEventListener('click', () => {
  if (!dayField.value) return;
  form.elements.after.value = dayField.value;
  form.elements.before.value = dayField.value;
  monthField.value = dayField.value.slice(0, 7);
  loadTimeline();
});

const initialParameters = new URLSearchParams(location.search);
for (const [key, value] of initialParameters) {
  const field = form.elements.namedItem(key);
  if (field) field.value = value;
}
monthField.value = initialParameters.get('month') || '';
dayField.value = initialParameters.get('day') || '';
if (!initialParameters.has('after') && !initialParameters.has('before')) {
  if (dayField.value) {
    form.elements.after.value = dayField.value;
    form.elements.before.value = dayField.value;
  } else if (/^\d{4}-\d{2}$/.test(monthField.value)) {
    const [year, month] = monthField.value.split('-').map(Number);
    form.elements.after.value = `${monthField.value}-01`;
    form.elements.before.value = `${monthField.value}-${String(new Date(year, month, 0).getDate()).padStart(2, '0')}`;
  }
}
loadTimeline({ restoreScroll: initialParameters.has('scroll') });
</script>
</body>
</html>'''


_PEOPLE_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>联系人沟通记忆 · 个人记忆库</title>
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
<h1><a href="/people">联系人</a></h1>
<p><a href="/">搜索记忆</a> · <a href="/timeline">时间线</a> · <a href="/inbox">收件箱</a></p>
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
  if (!response.ok) throw Error(value.error || '请求失败');
  return value;
}

function aliasesFrom(value) {
  return value.split(',').map(alias => alias.trim()).filter(Boolean);
}

function sourceLink(record, label = '打开来源记忆') {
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
  find.innerHTML = '<label>按姓名或别名查找联系人<input name="query"></label><button>查找</button>';
  find.elements.query.value = query;
  find.addEventListener('submit', event => {
    event.preventDefault(); loadList(find.elements.query.value.trim());
  });
  app.append(find);

  const create = document.createElement('form');
  create.innerHTML = '<h2>创建联系人</h2><label>姓名<input name="name" required></label>' +
    '<label>显示名称<input name="display_name"></label>' +
    '<label>别名<input name="aliases" placeholder="昵称、其他拼写"></label>' +
    '<label>备注<textarea name="remarks" placeholder="只记录你明确记下的沟通背景"></textarea></label>' +
    '<button>创建联系人</button>';
  create.addEventListener('submit', async event => {
    event.preventDefault();
    try {
      const form = new FormData(create);
      const person = await request('/api/people', {
        name: form.get('name'), display_name: form.get('display_name'),
        aliases: aliasesFrom(String(form.get('aliases') || '')),
        remarks: form.get('remarks'),
      });
      history.pushState({}, '', `/people/${person.id}`); await loadPerson(person.id);
    } catch (error) { status.textContent = error.message; }
  });
  app.append(create);

  try {
    const people = await request('/api/people' + (query ? '?' + new URLSearchParams({ q: query }) : ''));
    const list = section(query ? `“${query}”的匹配结果` : '联系人');
    if (!people.length) {
      const empty = document.createElement('p'); empty.className = 'muted';
      empty.textContent = '没有找到联系人。'; list.append(empty);
    }
    for (const person of people) {
      const item = document.createElement('article');
      const link = document.createElement('a'); link.href = `/people/${person.id}`;
      link.textContent = person.display_name;
      const canonical = document.createElement('div'); canonical.className = 'muted';
      canonical.textContent = person.display_name === person.name ? '' : person.name;
      const aliases = document.createElement('div'); aliases.className = 'muted';
      aliases.textContent = person.aliases.length ? `别名：${person.aliases.join('、')}` : '';
      item.append(link, canonical, aliases); list.append(item);
    }
    app.append(list);
    status.textContent = `${people.length} 位联系人`;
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
      canonical.textContent = `姓名：${person.name}`; app.append(canonical);
    }
    if (person.aliases.length) {
      const aliases = document.createElement('p'); aliases.className = 'muted';
      aliases.textContent = `别名：${person.aliases.join('、')}`; app.append(aliases);
    }

    const details = document.createElement('details');
    const summary = document.createElement('summary'); summary.textContent = '编辑联系人信息';
    const edit = document.createElement('form');
    edit.innerHTML = '<label>显示名称<input name="display_name"></label>' +
      '<label>别名<input name="aliases"></label>' +
      '<label>备注<textarea name="remarks" placeholder="手动记下需要回顾的沟通背景"></textarea></label>' +
      '<button>保存信息</button>';
    edit.elements.display_name.value = person.display_name;
    edit.elements.aliases.value = person.aliases.join(', ');
    edit.elements.remarks.value = person.remarks || '';
    edit.addEventListener('submit', async event => {
      event.preventDefault();
      try {
        await request(`/api/people/${person.id}`, {
          display_name: edit.elements.display_name.value,
          aliases: aliasesFrom(edit.elements.aliases.value),
          remarks: edit.elements.remarks.value,
        });
        await loadPerson(person.id);
      } catch (error) { status.textContent = error.message; }
    });
    details.append(summary, edit); app.append(details);

    const columns = document.createElement('div'); columns.className = 'columns';
    const pinned = section('置顶笔记');
    if (!person.pinned_notes.length) {
      const empty = document.createElement('p'); empty.className = 'muted';
      empty.textContent = '还没有置顶笔记。'; pinned.append(empty);
    }
    for (const note of person.pinned_notes) {
      const card = document.createElement('article');
      const text = document.createElement('pre'); text.textContent = note.content; card.append(text);
      const source = sourceLink(note); if (source) card.append(source);
      const editLink = document.createElement('a');
      editLink.className = 'source'; editLink.href = `#conversation-${note.id}`;
      editLink.textContent = '编辑笔记'; card.append(editLink);
      pinned.append(card);
    }
    columns.append(pinned);

    const noteForm = document.createElement('form');
    noteForm.innerHTML = '<h2>添加会议记录</h2><label>记录内容<textarea name="content" required></textarea></label>' +
      '<label>关联已有记忆编号<input name="memory_ids" placeholder="12, 18"></label>' +
      '<label><input type="checkbox" name="pinned"> 置顶此记录</label><button>保存会议记录</button>';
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

    const sheet = section('交流前回顾单');
    const sheetText = document.createElement('textarea');
    sheetText.readOnly = true;
    sheetText.setAttribute('aria-label', '交流前回顾单');
    sheetText.value = person.review_sheet || '';
    const copySheet = document.createElement('button');
    copySheet.type = 'button'; copySheet.textContent = '复制回顾单';
    copySheet.addEventListener('click', async () => {
      try {
        let copied = true;
        if (navigator.clipboard && window.isSecureContext) {
          await navigator.clipboard.writeText(sheetText.value);
        } else {
          sheetText.focus(); sheetText.select(); copied = document.execCommand('copy');
        }
        if (!copied) throw new Error('copy failed');
        status.textContent = '回顾单已复制。';
      } catch (error) { status.textContent = '复制失败，请选中回顾单后手动复制。'; }
    });
    sheet.append(sheetText, copySheet); app.append(sheet);

    const topics = section('待聊话题');
    const topicForm = document.createElement('form');
    topicForm.innerHTML = '<label>记下下次想聊的话题<textarea name="content" required placeholder="例如：问问最近的徒步路线"></textarea></label><button>添加待聊话题</button>';
    topicForm.addEventListener('submit', async event => {
      event.preventDefault();
      try {
        await request(`/api/people/${person.id}/topics`, { content: topicForm.elements.content.value });
        await loadPerson(person.id);
      } catch (error) { status.textContent = error.message; }
    });
    topics.append(topicForm);
    if (!(person.topics || []).length) {
      const empty = document.createElement('p'); empty.className = 'muted';
      empty.textContent = '还没有记录待聊话题。'; topics.append(empty);
    }
    for (const topic of person.topics || []) {
      const card = document.createElement('article');
      const text = document.createElement('textarea'); text.value = topic.content;
      text.disabled = Boolean(topic.completed_at);
      const save = document.createElement('button'); save.type = 'button'; save.textContent = '保存话题';
      save.disabled = Boolean(topic.completed_at);
      save.addEventListener('click', async () => {
        try {
          await request(`/api/people/${person.id}/topics/${topic.id}`, { content: text.value });
          await loadPerson(person.id);
        } catch (error) { status.textContent = error.message; }
      });
      const complete = document.createElement('button'); complete.type = 'button'; complete.className = 'secondary';
      complete.textContent = topic.completed_at ? '已聊' : '标记已聊'; complete.disabled = Boolean(topic.completed_at);
      complete.addEventListener('click', async () => {
        try {
          await request(`/api/people/${person.id}/topics/${topic.id}/complete`, {});
          await loadPerson(person.id);
        } catch (error) { status.textContent = error.message; }
      });
      const date = document.createElement('div'); date.className = 'muted';
      date.textContent = topic.completed_at ? `已聊 · ${topic.completed_at}` : `记录于 ${topic.created_at}`;
      card.append(date, text, save, complete); topics.append(card);
    }
    app.append(topics);

    const linked = section('按时间回顾关联记忆');
    const linkForm = document.createElement('form');
    linkForm.innerHTML = '<label>查找已有记忆<input name="query" required placeholder="搜索主题或短语"></label><button>搜索记忆</button>';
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
          heading.textContent = memory.title || `记忆 #${memory.id}`;
          const excerpt = document.createElement('p');
          excerpt.textContent = memory.snippet || '';
          const source = document.createElement('a');
          source.href = `/records/${memory.id}`;
          source.textContent = '打开记忆';
          details.append(heading, excerpt, source);
          const add = document.createElement('button');
          add.type = 'button';
          add.textContent = linkedIds.has(Number(memory.id)) ? '已关联' : '关联记忆';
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
          empty.textContent = '没有找到记忆。';
          memoryResults.append(empty);
        }
      } catch (error) { status.textContent = error.message; }
    });
    linked.append(linkForm, memoryResults);
    const linkedMemories = [...person.linked_memories].sort((left, right) =>
      (right.occurrence_date || right.created_at.slice(0, 10)).localeCompare(
        left.occurrence_date || left.created_at.slice(0, 10)
      ) || right.created_at.localeCompare(left.created_at) || right.id - left.id
    );
    for (const memory of linkedMemories) {
      const card = document.createElement('article');
      const date = document.createElement('div'); date.className = 'muted';
      date.textContent = `沟通日期：${memory.occurrence_date || memory.created_at.slice(0, 10)}`;
      const heading = document.createElement('h3'); heading.textContent = memory.title || `记忆 #${memory.id}`;
      const content = document.createElement('pre'); content.textContent = memory.content;
      const source = sourceLink(memory);
      const unlink = document.createElement('button'); unlink.className = 'secondary'; unlink.textContent = '取消关联';
      unlink.addEventListener('click', async () => {
        try {
          await request(`/api/people/${person.id}/unlink`, { memory_id: memory.id });
          await loadPerson(person.id);
        } catch (error) { status.textContent = error.message; }
      });
      card.append(date, heading, content); if (source) card.append(source); card.append(unlink); linked.append(card);
    }
    app.append(linked);

    const conversations = section('对话记录');
    const notes = [...person.conversations].sort((left, right) => left.created_at.localeCompare(right.created_at) || left.id - right.id);
    if (!notes.length) {
      const empty = document.createElement('p'); empty.className = 'muted';
      empty.textContent = '还没有对话记录。'; conversations.append(empty);
    }
    for (const note of notes) {
      const card = document.createElement('article');
      card.id = `conversation-${note.id}`;
      const date = document.createElement('div'); date.className = 'muted'; date.textContent = note.created_at;
      const text = document.createElement('textarea'); text.value = note.content;
      const save = document.createElement('button'); save.textContent = '保存笔记';
      save.addEventListener('click', async () => {
        try {
          await request(`/api/people/${person.id}/notes/${note.id}`, { content: text.value });
          await loadPerson(person.id);
        } catch (error) { status.textContent = error.message; }
      });
      const toggle = document.createElement('button'); toggle.className = 'secondary';
      toggle.textContent = note.pinned ? '取消置顶' : '置顶';
      toggle.addEventListener('click', async () => {
        try {
          await request(`/api/people/${person.id}/notes/${note.id}`, { pinned: !note.pinned });
          await loadPerson(person.id);
        } catch (error) { status.textContent = error.message; }
      });
      card.append(date, text); const source = sourceLink(note); if (source) card.append(source);
      for (const memory of note.memories) {
        const context = document.createElement('div'); context.className = 'muted';
        context.textContent = `关联的记忆 #${memory.id}：${memory.title || memory.content}`;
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
    .catch(() => { window.location.assign('/?' + new URLSearchParams({ person: queryName })); });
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
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>快速收集箱 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 980px; margin: 2rem auto; padding: 0 1rem; }
form, article, .toolbar { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
label { display: block; margin: .6rem 0; }
input, textarea { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
textarea { min-height: 5rem; }
button { padding: .5rem .7rem; margin: .2rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
button.secondary { background: #526171; }
button.danger { background: #a43a3a; }
button:disabled { opacity: .6; cursor: wait; }
.muted { color: #65717e; font-size: .9rem; }
.pill { display: inline-block; background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; margin: .15rem; }
.meta { color: #65717e; font-size: .9rem; }
.content { white-space: pre-wrap; overflow-wrap: anywhere; margin: .7rem 0; }
.actions { display: flex; gap: .35rem; flex-wrap: wrap; margin-top: .7rem; }
.select-item { display: flex; gap: .5rem; align-items: start; }
.select-item input { width: auto; margin-top: .35rem; }
a { color: #145fc0; }
</style>
<body>
<h1>快速收集箱</h1>
<p><a href="/">搜索记忆</a> · <a href="/inbox">收集箱</a> · <a href="/review">今日复习</a> · <a href="/people">联系人</a></p>
<form id="capture">
  <label>先记下来，稍后再整理<textarea name="content" required autofocus placeholder="写下一句话，或直接粘贴 https://... 链接"></textarea></label>
  <label>标签（可选，用逗号分隔）<input name="tags" placeholder="例如：待读, 灵感"></label>
  <button>立即保存</button>
</form>
<section class="toolbar" aria-label="批量操作">
  <strong id="count">正在加载未整理条目…</strong>
  <label>给选中条目追加标签<input id="batch-tags" placeholder="用逗号分隔，例如：本周整理"></label>
  <button id="batch-tag" type="button">批量添加标签</button>
  <button id="refresh" class="secondary" type="button">刷新</button>
</section>
<div id="status" class="muted" aria-live="polite"></div>
<main id="items"></main>
<script>
const status = document.querySelector('#status');
const items = document.querySelector('#items');
const count = document.querySelector('#count');
const captureForm = document.querySelector('#capture');
const batchTags = document.querySelector('#batch-tags');

async function request(path, data) {
  const response = await fetch(path, {
    method: data === undefined ? 'GET' : 'POST',
    headers: data === undefined ? {} : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const value = await response.json();
  if (!response.ok) throw Error(value.error || '请求失败');
  return value;
}

function selectedIds() {
  return [...document.querySelectorAll('input[data-item-id]:checked')].map(input => Number(input.dataset.itemId));
}

function render(item) {
  const article = document.createElement('article');
  const select = document.createElement('label');
  select.className = 'select-item';
  const checkbox = document.createElement('input');
  checkbox.type = 'checkbox'; checkbox.dataset.itemId = item.id;
  select.append(checkbox, document.createTextNode(`选择条目 #${item.id}`));
  const heading = document.createElement('h2');
  heading.textContent = `收集于 ${item.captured_at}`;
  const meta = document.createElement('div');
  meta.className = 'meta';
  meta.textContent = item.source ? `来源：${item.source}` : '来源：网页快速收集';
  const content = document.createElement('div');
  content.className = 'content'; content.textContent = item.content;
  article.append(select, heading, meta, content);
  if (item.source_url && /^https?:\/\//i.test(item.source_url)) {
    const source = document.createElement('a');
    source.href = item.source_url; source.rel = 'noreferrer'; source.target = '_blank'; source.textContent = item.source_url;
    article.append(source);
  }
  const tags = document.createElement('div');
  for (const tag of item.tags || []) {
    const pill = document.createElement('span'); pill.className = 'pill'; pill.textContent = `#${tag}`; tags.append(pill);
  }
  article.append(tags);
  const actions = document.createElement('div'); actions.className = 'actions';
  const run = (label, handler, className = '') => {
    const button = document.createElement('button'); button.type = 'button'; button.textContent = label; if (className) button.className = className;
    button.addEventListener('click', async () => { button.disabled = true; try { await handler(); await load(); } catch (error) { status.textContent = error.message; button.disabled = false; } });
    actions.append(button);
  };
  run('编辑内容', async () => {
    const value = prompt('编辑收集内容', item.content);
    if (value !== null) await request(`/api/inbox/${item.id}/edit`, { content: value });
  });
  run('设置标签', async () => {
    const value = prompt('设置标签，用逗号分隔', (item.tags || []).join(', '));
    if (value !== null) await request(`/api/inbox/${item.id}/tag`, { tags: value.split(',').map(tag => tag.trim()).filter(Boolean) });
  });
  run('转为正式记忆', async () => {
    const title = prompt('正式记忆标题（可留空）', '');
    if (title !== null) await request(`/api/inbox/${item.id}/promote`, { title: title.trim() || null });
  });
  run('丢弃', async () => {
    if (confirm('确定丢弃这条收集内容吗？')) await request(`/api/inbox/${item.id}/discard`, {});
  }, 'danger');
  article.append(actions);
  return article;
}

async function load() {
  items.replaceChildren();
  try {
    const values = await request('/api/inbox?status=open&limit=500');
    count.textContent = `还有 ${values.length} 条未整理内容`;
    status.textContent = values.length ? '选中条目后可以批量添加标签。' : '收集箱是空的，先记录一条想法吧。';
    for (const item of values) items.append(render(item));
  } catch (error) { count.textContent = '无法读取收集箱'; status.textContent = error.message; }
}

captureForm.addEventListener('submit', async event => {
  event.preventDefault();
  try {
    const form = new FormData(captureForm);
    await request('/api/inbox', {
      content: form.get('content'),
      tags: String(form.get('tags') || '').split(',').map(tag => tag.trim()).filter(Boolean),
      source: 'web',
    });
    captureForm.reset(); status.textContent = '已保存。'; await load();
  } catch (error) { status.textContent = error.message; }
});

document.querySelector('#batch-tag').addEventListener('click', async () => {
  const ids = selectedIds();
  const tags = batchTags.value.split(',').map(tag => tag.trim()).filter(Boolean);
  if (!ids.length) { status.textContent = '请先选择要添加标签的条目。'; return; }
  if (!tags.length) { status.textContent = '请输入至少一个标签。'; return; }
  try { await request('/api/inbox/batch-tag', { ids, tags }); batchTags.value = ''; status.textContent = '标签已批量添加。'; await load(); }
  catch (error) { status.textContent = error.message; }
});
document.querySelector('#refresh').addEventListener('click', load);
load();
</script>
</body>
</html>'''


_DUPLICATES_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>相似记忆审阅 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 1100px; margin: 2rem auto; padding: 0 1rem; }
header, article, .group { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
a { color: #145fc0; }
button { padding: .6rem .8rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
button.secondary { background: #526171; }
button:disabled { opacity: .6; cursor: wait; }
input[type="radio"] { display: inline; width: auto; margin: .2rem .35rem .2rem 0; }
.group-header, .actions, .meta { display: flex; align-items: center; gap: .6rem; flex-wrap: wrap; }
.comparison { display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: .8rem; }
.comparison article { margin: 0; }
.comparison h3 { margin-top: 0; }
.filter-form { display: flex; align-items: end; gap: .7rem; flex-wrap: wrap; margin: 1rem 0; }
.filter-form label { display: grid; gap: .25rem; }
.filter-form input { box-sizing: border-box; width: min(24rem, 100%); padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; font: inherit; }
.muted { color: #65717e; font-size: .9rem; }
.pill { background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; }
.source { overflow-wrap: anywhere; }
.content { white-space: pre-wrap; overflow-wrap: anywhere; }
.excerpt { background: #f2f6fa; border-left: 3px solid #6592c6; margin: .5rem 0 1rem; padding: .6rem .8rem; white-space: pre-wrap; overflow-wrap: anywhere; }
.merged-result { border-color: #72a57b; }
textarea { display: block; width: 100%; box-sizing: border-box; min-height: 12rem; padding: .6rem; border: 1px solid #b9c2cc; border-radius: 5px; font: inherit; }
.actions { margin-top: .8rem; }
.filters { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: .7rem; align-items: end; background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
.filters label { display: block; font-size: .9rem; }
.filters input { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
.snippet { background: #f6f8fa; border-left: 3px solid #9eb6d0; margin: .5rem 0; padding: .55rem .75rem; white-space: pre-wrap; }
.merge-result { border: 2px solid #6eaf80; }
</style>
<body>
<header>
  <h1>相似记忆审阅</h1>
  <p>逐组对照完整原文与来源。确认合并时可编辑合并正文；选择分别保留后，该组将从待审列表中移除。</p>
  <p><a href="/">返回记忆搜索</a> · <a href="/timeline">时间线</a></p>
  <form id="duplicate-filter-form" class="filter-form" action="/duplicates" method="get">
    <label>搜索关键词<input id="duplicate-search" name="q" type="search" placeholder="筛选包含相关词的候选记忆"></label>
    <label>标签<input id="duplicate-tag" name="tag" placeholder="输入一个标签"></label>
    <button type="submit">筛选候选</button>
  </form>
  <button id="refresh" class="secondary" type="button">刷新候选组</button>
  <p id="status" class="muted" aria-live="polite">正在查找相似记忆…</p>
  <div id="merge-result" aria-live="polite"></div>
</header>
<main id="groups"></main>
<script>
const status = document.querySelector('#status');
const groups = document.querySelector('#groups');
const mergeResult = document.querySelector('#merge-result');

async function request(path, options) {
  const response = await fetch(path, options);
  const value = await response.json();
  if (!response.ok) throw Error(value.error || '请求失败');
  return value;
}

function appendMetadata(target, record) {
  for (const tag of record.tags || []) {
    const pill = document.createElement('a');
    pill.className = 'pill';
    pill.href = '/duplicates?' + new URLSearchParams({ tag });
    pill.textContent = `#${tag}`;
    target.append(pill);
  }
  for (const value of [record.record_type, record.created_at && `记录时间：${record.created_at}`,
                       record.occurrence_date && `发生日期：${record.occurrence_date}`]) {
    if (!value) continue;
    const pill = document.createElement('span');
    pill.className = 'pill';
    pill.textContent = value;
    target.append(pill);
  }
}

function sourceDetails(target, record) {
  const source = document.createElement('p');
  source.className = 'muted source';
  const labels = [];
  if (record.source_file) labels.push(`来源文件：${record.source_file}`);
  if (record.source_conversation_id) labels.push(`会话：${record.source_conversation_id}`);
  if (record.source_conversation_branch) labels.push(`分支：${record.source_conversation_branch}`);
  if (record.source_url) labels.push(`来源网址：${record.source_url}`);
  source.textContent = labels.length ? labels.join(' · ') : '未记录外部来源';
  target.append(source);
  if (record.source_url && /^https?:\/\//i.test(record.source_url)) {
    const link = document.createElement('a');
    link.href = record.source_url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.textContent = '打开原始来源';
    target.append(link, document.createTextNode(' · '));
  }
  const details = document.createElement('a');
  details.href = `/records/${encodeURIComponent(record.id)}`;
  details.textContent = '打开记忆详情';
  target.append(details);
}

function renderRecord(record, group, index) {
  const article = document.createElement('article');
  const heading = document.createElement('h3');
  heading.textContent = record.title || `记忆 #${record.id}`;
  article.append(heading);
  const choice = document.createElement('label');
  const radio = document.createElement('input');
  radio.type = 'radio';
  radio.name = `keep-${group.id}`;
  radio.value = record.id;
  radio.checked = index === 0;
  choice.append(radio, document.createTextNode(' 将此条作为合并后的记忆'));
  article.append(choice);
  const metadata = document.createElement('div');
  metadata.className = 'meta';
  appendMetadata(metadata, record);
  article.append(metadata);
  const excerptHeading = document.createElement('h4');
  excerptHeading.textContent = '相似内容片段';
  const excerpt = document.createElement('div');
  excerpt.className = 'excerpt';
  const similar = group.similar_content?.[index];
  excerpt.textContent = similar || `${String(record.content || '').slice(0, 280)}${String(record.content || '').length > 280 ? '…' : ''}`;
  article.append(excerptHeading, excerpt);
  sourceDetails(article, record);
  const snippet = index === 0 ? group.snippet_left : group.snippet_right;
  if (snippet) {
    const snippetLabel = document.createElement('p');
    snippetLabel.className = 'muted';
    snippetLabel.textContent = '相似内容片段';
    const snippetPreview = document.createElement('blockquote');
    snippetPreview.className = 'snippet';
    snippetPreview.textContent = snippet;
    article.append(snippetLabel, snippetPreview);
  }
  const content = document.createElement('pre');
  content.className = 'content';
  content.textContent = record.content || '';
  article.append(content);
  return article;
}

function showMergedRecord(record) {
  mergeResult.replaceChildren();
  const article = document.createElement('article');
  article.className = 'merge-result';
  const heading = document.createElement('h2');
  heading.textContent = '合并结果已保存';
  const title = document.createElement('h3');
  title.textContent = record.title || `记忆 #${record.id}`;
  const metadata = document.createElement('div');
  metadata.className = 'meta';
  appendMetadata(metadata, record);
  const content = document.createElement('pre');
  content.className = 'content';
  content.textContent = record.content || '';
  article.append(heading, title, metadata, content);

  const sources = record.merged_sources || [];
  if (sources.length) {
    const sourceHeading = document.createElement('h4');
    sourceHeading.textContent = '已保留的来源信息';
    article.append(sourceHeading);
    for (const source of sources) {
      const provenance = document.createElement('p');
      provenance.className = 'muted';
      provenance.textContent = [
        source.title || `记忆 #${source.id}`,
        source.source_file ? `来源文件：${source.source_file}` : '',
        source.source_conversation_id ? `会话：${source.source_conversation_id}` : '',
        source.source_conversation_branch ? `分支：${source.source_conversation_branch}` : '',
        source.source_url ? `来源网址：${source.source_url}` : '',
      ].filter(Boolean).join(' · ');
      article.append(provenance);
      if (source.source_url && /^https?:\/\//i.test(source.source_url)) {
        const link = document.createElement('a');
        link.href = source.source_url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = '打开原始来源';
        article.append(link);
      }
    }
  } else {
    sourceDetails(article, record);
  }
  const query = record.title || (record.content || '').trim().split(/\s+/).slice(0, 8).join(' ');
  if (query) {
    const search = document.createElement('a');
    search.href = '/?' + new URLSearchParams({ q: query });
    search.textContent = '搜索合并后的记忆';
    article.append(search);
  }
  const details = document.createElement('a');
  details.href = `/records/${encodeURIComponent(record.id)}`;
  details.textContent = '打开合并后的记忆详情';
  article.append(document.createTextNode(' · '), details);
  mergeResult.append(article);
}

function renderGroup(group) {
  const section = document.createElement('section');
  section.className = 'group';
  const heading = document.createElement('div');
  heading.className = 'group-header';
  const title = document.createElement('h2');
  title.textContent = `相似候选组（${group.records.length} 条）`;
  const score = document.createElement('span');
  score.className = 'pill';
  score.textContent = `相似度 ${(Number(group.score) * 100).toFixed(0)}%`;
  heading.append(title, score);
  section.append(heading);
  const comparison = document.createElement('div');
  comparison.className = 'comparison';
  for (const [index, record] of group.records.entries()) comparison.append(renderRecord(record, group, index));
  section.append(comparison);

  const mergeLabel = document.createElement('label');
  mergeLabel.textContent = '确认后的正文（合并时会附上所有原文和来源信息）';
  const mergedContent = document.createElement('textarea');
  mergedContent.value = group.records[0].content || '';
  mergeLabel.append(mergedContent);
  section.append(mergeLabel);
  let contentEdited = false;
  mergedContent.addEventListener('input', () => { contentEdited = true; });
  group.records.forEach((record, index) => {
    const radio = section.querySelector(`input[name="keep-${CSS.escape(String(group.id))}"][value="${record.id}"]`);
    radio?.addEventListener('change', () => {
      if (!contentEdited) mergedContent.value = record.content || '';
    });
  });

  const actions = document.createElement('div');
  actions.className = 'actions';
  const merge = document.createElement('button');
  merge.textContent = '确认合并';
  merge.addEventListener('click', async () => {
    const keepId = Number(section.querySelector(`input[name="keep-${CSS.escape(String(group.id))}"]:checked`)?.value);
    const mergeIds = group.records.map(record => Number(record.id)).filter(id => id !== keepId);
    if (!keepId || !mergeIds.length || !mergedContent.value.trim()) {
      status.textContent = '请选择保留条目，并填写非空的合并正文。';
      return;
    }
    merge.disabled = true;
    status.textContent = '正在合并…';
    try {
      const result = await request('/api/duplicates/merge', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ keep_id: keepId, merge_ids: mergeIds, content: mergedContent.value }),
      });
      await loadGroups('已合并，并更新了候选列表。');
      status.textContent = '已合并。请核对下方保留的正文、标签与来源信息。';
      if (result.record) groups.prepend(renderMergeResult(result.record));
    } catch (error) {
      status.textContent = error.message;
      merge.disabled = false;
    }
  });
  const keep = document.createElement('button');
  keep.className = 'secondary';
  keep.textContent = '分别保留这些条目';
  keep.addEventListener('click', async () => {
    keep.disabled = true;
    status.textContent = '正在记录审阅结果…';
    try {
      await request('/api/duplicates/keep', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ids: group.records.map(record => Number(record.id)) }),
      });
      await loadGroups('已标记为分别保留。');
    } catch (error) {
      status.textContent = error.message;
      keep.disabled = false;
    }
  });
  actions.append(merge, keep);
  section.append(actions);
  return section;
}

function renderMergeResult(record) {
  const section = document.createElement('section');
  section.className = 'group merged-result';
  const heading = document.createElement('h2');
  heading.textContent = `合并完成：${record.title || `记忆 #${record.id}`}`;
  const metadata = document.createElement('div');
  metadata.className = 'meta';
  appendMetadata(metadata, record);
  const content = document.createElement('pre');
  content.className = 'content';
  content.textContent = record.content || '';
  section.append(heading, metadata);
  sourceDetails(section, record);
  section.append(content);
  if (record.merged_sources?.length) {
    const sourceHeading = document.createElement('h3');
    sourceHeading.textContent = `已保留 ${record.merged_sources.length} 条原始来源信息`;
    const list = document.createElement('ul');
    for (const source of record.merged_sources) {
      const item = document.createElement('li');
      const labels = [source.source_file, source.source_conversation_id, source.source_url].filter(Boolean);
      item.textContent = [source.title || `记忆 #${source.id}`, ...labels].join(' · ');
      if (/^https?:\/\//i.test(source.source_url || '')) {
        const link = document.createElement('a');
        link.href = source.source_url;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.textContent = ' · 打开来源';
        item.append(link);
      }
      list.append(item);
    }
    section.append(sourceHeading, list);
  }
  const searchLink = document.createElement('a');
  const query = record.title || String(record.content || '').trim().split(/\s+/).slice(0, 8).join(' ');
  searchLink.href = '/?' + new URLSearchParams({ q: query });
  searchLink.textContent = '搜索合并后的记忆';
  section.append(searchLink);
  return section;
}

const filterForm = document.querySelector('#duplicate-filter-form');
const searchInput = document.querySelector('#duplicate-search');
const tagInput = document.querySelector('#duplicate-tag');
const initialParameters = new URLSearchParams(location.search);
searchInput.value = initialParameters.get('q') || '';
tagInput.value = initialParameters.get('tag') || '';

async function loadGroups(message) {
  groups.replaceChildren();
  status.textContent = '正在查找相似记忆…';
  try {
    const parameters = new URLSearchParams();
    if (searchInput.value.trim()) parameters.set('q', searchInput.value.trim());
    if (tagInput.value.trim()) parameters.set('tag', tagInput.value.trim());
    const query = parameters.toString();
    const values = await request('/api/duplicates' + (query ? `?${query}` : ''));
    const candidates = Array.isArray(values) ? values : values.groups;
    if (!candidates?.length) {
      status.textContent = message || '没有待审阅的相似记忆。';
      return;
    }
    status.textContent = message || `找到 ${candidates.length} 组相似记忆。`;
    for (const group of candidates) groups.append(renderGroup(group));
  } catch (error) {
    status.textContent = error.message;
  }
}

filterForm.addEventListener('submit', event => {
  event.preventDefault();
  const parameters = new URLSearchParams();
  if (searchInput.value.trim()) parameters.set('q', searchInput.value.trim());
  if (tagInput.value.trim()) parameters.set('tag', tagInput.value.trim());
  const query = parameters.toString();
  history.replaceState(null, '', '/duplicates' + (query ? `?${query}` : ''));
  loadGroups();
});
document.querySelector('#refresh').addEventListener('click', () => loadGroups());
loadGroups();
</script>
</body>
</html>'''


_MEMORY_MAP_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>记忆关系图 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 1120px; margin: 2rem auto; padding: 0 1rem; }
a { color: #145fc0; }
.panel, article { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
.muted { color: #65717e; font-size: .9rem; }
.actions { display: flex; align-items: center; gap: .6rem; flex-wrap: wrap; }
button { padding: .5rem .7rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
button:disabled { opacity: .55; cursor: wait; }
.secondary { background: #526171; }
.map-scroll { overflow: auto; }
svg { display: block; width: 100%; min-width: 680px; height: auto; min-height: 420px; background: #fbfcfd; border-radius: 7px; }
.edge { stroke: #bac7d4; stroke-width: 2; }
.edge-label { fill: #65717e; font-size: 13px; text-anchor: middle; }
.node { cursor: pointer; }
.node rect { stroke-width: 2; }
.node text { fill: #20252d; font-size: 15px; text-anchor: middle; dominant-baseline: middle; pointer-events: none; }
.node-memory rect { fill: #e9f2ff; stroke: #72a4de; }
.node-person rect { fill: #e8f6ef; stroke: #6ab58c; }
.node-tag rect { fill: #fff3df; stroke: #e4ae5f; }
.node-root rect { stroke: #145fc0; stroke-width: 3; }
.node:hover rect, .node:focus rect { filter: brightness(.96); }
.node-list { display: grid; grid-template-columns: repeat(auto-fit, minmax(250px, 1fr)); gap: .65rem; }
.node-card { border: 1px solid #dce1e6; border-radius: 7px; padding: .7rem; overflow-wrap: anywhere; }
.node-card p { margin: .2rem 0 .55rem; }
@media (max-width: 650px) { body { margin-top: 1rem; } }
</style>
<body>
<h1>记忆关系图</h1>
<p><a href="/">返回搜索</a> · <a id="root-detail" href="/">打开起点记忆</a></p>
<section class="panel">
  <div class="actions"><button id="back-root" class="secondary" type="button">返回起点</button><span id="status" class="muted" aria-live="polite">正在读取本地关联并匹配相关记忆…</span></div>
  <p class="muted">人物、标签和显式记忆关联来自本地保存的数据。“相关记忆”会根据本地标题、正文和标签即时匹配，属于推荐结果，不会保存为关联。点击节点可打开记忆详情或人物、标签筛选结果；展开关系可继续浏览。</p>
  <div class="map-scroll"><svg id="map" viewBox="0 0 960 620" role="img" aria-label="记忆、人物和标签关系图"></svg></div>
</section>
<section class="panel"><h2>当前关系</h2><div id="nodes" class="node-list"></div></section>
<script>
const status = document.querySelector('#status');
const svg = document.querySelector('#map');
const nodeList = document.querySelector('#nodes');
const params = new URLSearchParams(location.search);
const rootKind = params.get('kind') || 'memory';
const rootId = params.get('id') || '';
const rootNodeId = `${rootKind}:${rootId}`;
const nodes = new Map();
const edges = new Map();
const expanded = new Set();
let focusId = rootNodeId;

function destination(node) {
  if (node.href) return node.href;
  if (node.type === 'memory') return `/records/${encodeURIComponent(node.entity_id)}`;
  if (node.type === 'person' || node.type === 'person-name') {
    return '/people?' + new URLSearchParams({ name: node.label || node.entity_id });
  }
  if (node.type === 'tag') return '/?' + new URLSearchParams({ tag: node.entity_id });
  return node.href || '#';
}

async function expandNode(node) {
  if (!node?.expandable) return;
  if (expanded.has(node.id)) {
    focusId = node.id;
    render();
    status.textContent = `正在查看“${node.title || node.label}”的已展开关系。`;
    return;
  }
  status.textContent = `正在展开“${node.title || node.label}”并匹配相关记忆…`;
  try {
    const kind = node.id.slice(0, node.id.indexOf(':'));
    const identifier = kind === 'person-name' || kind === 'tag'
      ? node.entity_id
      : node.id.slice(node.id.indexOf(':') + 1);
    const response = await fetch(`/api/memory-map/${encodeURIComponent(kind)}/${encodeURIComponent(identifier)}`);
    const value = await response.json();
    if (!response.ok) throw Error(value.error || '无法读取关系');
    if (value.focus) nodes.set(value.focus.id, { ...value.focus, href: destination(value.focus) });
    for (const item of value.nodes || []) nodes.set(item.id, { ...item, href: destination(item) });
    for (const edge of value.edges || []) edges.set(`${edge.source}\u0000${edge.target}\u0000${edge.type}`, edge);
    expanded.add(node.id);
    focusId = node.id;
    render();
    const count = (value.nodes || []).length;
    status.textContent = count ? `已展开 ${count} 个节点，相关记忆为本地内容匹配结果。` : '没有发现相邻节点。';
  } catch (error) { status.textContent = error.message; }
}

function svgElement(name, attributes = {}) {
  const element = document.createElementNS('http://www.w3.org/2000/svg', name);
  for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
  return element;
}

function renderMap() {
  svg.replaceChildren();
  const values = [...nodes.values()];
  if (!values.length) return;
  const root = nodes.get(rootNodeId) || values[0];
  const center = { x: 480, y: 310 };
  const others = values.filter(node => node.id !== root.id);
  const positions = new Map([[root.id, center]]);
  const radiusX = 350, radiusY = 235;
  others.forEach((node, index) => {
    const angle = -Math.PI / 2 + 2 * Math.PI * index / Math.max(others.length, 1);
    positions.set(node.id, { x: center.x + radiusX * Math.cos(angle), y: center.y + radiusY * Math.sin(angle) });
  });
  for (const edge of edges.values()) {
    const from = positions.get(edge.source), to = positions.get(edge.target);
    if (!from || !to) continue;
    svg.append(svgElement('line', { x1: from.x, y1: from.y, x2: to.x, y2: to.y, class: 'edge' }));
    const label = svgElement('text', { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 - 5, class: 'edge-label' });
    label.textContent = edge.type === 'related'
      ? `本地匹配 · ${edge.label || '相关记忆'}`
      : edge.label || edge.type || '关联';
    svg.append(label);
  }
  for (const node of values) {
    const point = positions.get(node.id);
    const link = svgElement('a', { href: destination(node), 'aria-label': `打开${node.type === 'memory' ? '记忆' : node.type === 'person' ? '人物' : '标签'}：${node.title || node.label}` });
    const group = svgElement('g', { class: `node node-${node.type || node.kind}${node.id === root.id ? ' node-root' : ''}`, tabindex: '0', role: 'link' });
    group.append(svgElement('rect', { x: point.x - 88, y: point.y - 29, width: 176, height: 58, rx: 12 }));
    const title = svgElement('text', { x: point.x, y: point.y });
    title.textContent = (node.title || node.label || node.id).slice(0, 22);
    group.append(title);
    link.append(group);
    svg.append(link);
  }
}

function renderList() {
  nodeList.replaceChildren();
  const current = nodes.get(focusId);
  const heading = document.createElement('p');
  heading.className = 'muted';
  heading.textContent = `当前展开：${current?.title || current?.label || '起点'}；已发现 ${nodes.size} 个节点。`;
  nodeList.append(heading);
  const focusEdges = [...edges.values()].filter(edge => edge.source === focusId || edge.target === focusId);
  const relatedIds = new Set(focusEdges.flatMap(edge => [edge.source, edge.target]));
  relatedIds.delete(focusId);
  const related = [...relatedIds].map(id => nodes.get(id)).filter(Boolean);
  if (!related.length) {
    const empty = document.createElement('p'); empty.className = 'muted'; empty.textContent = '此处没有发现相邻节点。'; nodeList.append(empty); return;
  }
  for (const node of related) {
    const card = document.createElement('article'); card.className = 'node-card';
    const link = document.createElement('a'); link.href = destination(node); link.textContent = node.title || node.label || node.id;
    const nodeEdges = focusEdges.filter(edge => edge.source === node.id || edge.target === node.id);
    const relationLabels = [];
    if (node.type === 'memory' && nodeEdges.some(edge => edge.type === 'related')) relationLabels.push('本地内容匹配推荐');
    if (node.type === 'memory' && nodeEdges.some(edge => edge.type === 'knowledge')) relationLabels.push('已保存的显式关联');
    if (node.type === 'memory' && !relationLabels.length) relationLabels.push('记忆');
    if (node.type === 'person' || node.type === 'person-name') relationLabels.push('人物');
    if (node.type === 'tag') relationLabels.push('标签');
    const type = document.createElement('p'); type.className = 'muted'; type.textContent = relationLabels.join(' · ') || '关联节点';
    card.append(type, link);
    if (node.expandable) {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'secondary'; button.textContent = expanded.has(node.id) ? '查看关系' : '展开关系';
      button.addEventListener('click', () => expandNode(node)); card.append(document.createTextNode(' · '), button);
    }
    nodeList.append(card);
  }
}

function render() { renderMap(); renderList(); }
document.querySelector('#back-root').addEventListener('click', () => { focusId = rootNodeId; render(); status.textContent = '已返回起点。'; });
document.querySelector('#root-detail').href = `/records/${encodeURIComponent(rootId)}`;
if (!rootId || !/^\d+$/.test(rootId) || rootKind !== 'memory') {
  status.textContent = '关系图需要从一条记忆打开。';
} else {
  expandNode({ id: rootNodeId, type: 'memory', entity_id: rootId, title: `记忆 #${rootId}`, expandable: true });
}
</script>
</body>
</html>'''


def _topic_digest_list_page(query: str, digests: list[dict[str, object]]) -> str:
    entries = []
    for digest in digests:
        digest_id = int(digest["id"])
        title = html.escape(str(digest["title"]))
        updated_at = html.escape(str(digest["updated_at"]))
        preview = html.escape(" ".join(str(digest["body"]).split())[:280])
        entries.append(
            f'<article><h2><a href="/topic-digests/{digest_id}">{title}</a></h2>'
            f'<p class="muted">更新于 {updated_at}</p><p>{preview}</p></article>'
        )
    items = "".join(entries) if entries else '<p class="muted">没有找到主题摘要。</p>'
    return _render_topic_digest_template(
        _TOPIC_DIGEST_LIST_PAGE,
        {"__QUERY__": html.escape(query, quote=True), "__ITEMS__": items},
    )


def _topic_digest_detail_page(digest: dict[str, object]) -> str:
    digest_id = int(digest["id"])
    title = html.escape(str(digest["title"]), quote=True)
    body = html.escape(str(digest["body"]), quote=False)
    memory_items = []
    for memory in digest["memories"]:
        memory_id = int(memory["id"])
        memory_title = html.escape(str(memory["title"]))
        href = html.escape(f"/records/{memory_id}", quote=True)
        created_at = html.escape(str(memory["created_at"]))
        memory_items.append(
            f'<li data-memory-id="{memory_id}"><a href="{href}">{memory_title}</a> '
            f'<span class="muted">· {created_at}</span> '
            '<button type="button" data-remove-memory>移除引用</button></li>'
        )
    return _render_topic_digest_template(
        _TOPIC_DIGEST_DETAIL_PAGE,
        {
            "__ID__": str(digest_id),
            "__TITLE__": title,
            "__BODY__": body,
            "__MEMORIES__": "".join(memory_items),
        },
    )


def _render_topic_digest_template(template: str, replacements: dict[str, str]) -> str:
    pattern = re.compile("|".join(re.escape(token) for token in replacements))
    return pattern.sub(lambda match: replacements[match.group()], template)


def _topic_digest_draft(title: str, memories: list[dict[str, object]]) -> str:
    clean_title = " ".join(title.splitlines()).strip()
    lines = [f"# {clean_title}", "", "按记忆时间整理的来源记录，可继续编辑。", "", "## 来源记忆", ""]
    for memory in memories:
        memory_title = " ".join(str(memory["title"]).splitlines()).strip() or f"记忆 #{memory['id']}"
        created_at = str(memory["created_at"])
        people = memory.get("people", [])
        tags = memory.get("tags", [])
        lines.extend(
            [
                f"### {created_at[:10]} · {memory_title}",
                "",
            ]
        )
        if people:
            lines.append("人物：" + "、".join(str(person) for person in people))
        if tags:
            lines.append("标签：" + "、".join(str(tag) for tag in tags))
        if people or tags:
            lines.append("")
        lines.extend(
            [
                str(memory["content"]).strip(),
                "",
                f"来源：[打开原始记忆](/records/{int(memory['id'])})",
                "",
            ]
        )
    return "\n".join(lines).rstrip() + "\n"


def _topic_memory_sort_key(memory: dict[str, object]) -> tuple[datetime, int]:
    timestamp = datetime.fromisoformat(str(memory["created_at"]).replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc), int(memory["id"])


def _add_source_context_action(memory: dict[str, object]) -> None:
    source_fields = ("source_url", "source_conversation_id", "source_file")
    if any(str(memory.get(field) or "").strip() for field in source_fields):
        memory["source_context_action"] = {
            "label": "查看同源记录",
            "href": f"/api/memories/{memory['id']}/source-context",
        }


def _render_export_csv(records: list[dict[str, object]]) -> str:
    fields = (
        "id",
        "title",
        "content",
        "tags",
        "source",
        "source_url",
        "source_file",
        "source_conversation_id",
        "source_conversation_branch",
        "created_at",
    )
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=fields, lineterminator="\r\n")
    writer.writeheader()
    for record in records:
        writer.writerow(
            {
                **record,
                "tags": json.dumps(record.get("tags") or [], ensure_ascii=False),
            }
        )
    return output.getvalue()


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
    reading_queue = ReadingQueueStore(memory_store=store)
    project_packs = ProjectPackStore(store.db_path)
    inbox_store = inbox or InboxStore(store.db_path)
    people_data = people_store or PeopleStore(store.db_path)
    review_cards = ReviewCardStore(memory_store=store)
    related_memories = RelatedMemoryStore(memory_store=store)
    memory_map = MemoryMapStore(memory_store=store)
    smart_collections = SmartCollectionStore(memory_store=store)
    topic_digests = TopicDigestStore(memory_store=store)
    pending_context_cards: dict[str, tuple[float, tuple[int, ...], str, str]] = {}
    from memory_hub.duplicate_review import find_groups, mark_kept, merge_records

    class Handler(BaseHTTPRequestHandler):
        def _send(
            self,
            status: int,
            body: str,
            content_type: str,
            *,
            download_name: str | None = None,
        ) -> None:
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if download_name is not None:
                encoded = quote(download_name, safe="")
                self.send_header(
                    "Content-Disposition",
                    f'attachment; filename="{download_name}"; filename*=UTF-8\'\'{encoded}',
                )
            self.end_headers()
            self.wfile.write(data)

        def _json(self, status: int, value: object) -> None:
            self._send(status, json.dumps(value, ensure_ascii=False), "application/json; charset=utf-8")

        def _bytes(
            self,
            status: int,
            body: bytes,
            content_type: str,
            *,
            download_name: str | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            if download_name is not None:
                fallback = f"project-pack-{download_name}.zip"
                encoded = quote(download_name, safe="")
                self.send_header(
                    "Content-Disposition",
                    f"attachment; filename=\"{fallback}\"; filename*=UTF-8''{encoded}.zip",
                )
            self.end_headers()
            self.wfile.write(body)

        def _audio(self, path: Path, content_type: str) -> None:
            size = path.stat().st_size
            start, end = 0, size - 1
            status = 200
            byte_range = self.headers.get("Range")
            if byte_range is not None:
                match = re.fullmatch(r"bytes=(\d*)-(\d*)", byte_range.strip())
                if match is None or size == 0:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                first, last = match.groups()
                if first:
                    start = int(first)
                    end = min(int(last), size - 1) if last else size - 1
                elif last:
                    suffix_length = int(last)
                    start = max(0, size - suffix_length)
                else:
                    start = size
                if start >= size or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    return
                status = 206

            length = end - start + 1 if size else 0
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            with path.open("rb") as audio_file:
                audio_file.seek(start)
                remaining = length
                while remaining and (chunk := audio_file.read(min(64 * 1024, remaining))):
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def _body_json(self) -> dict[str, object]:
            length = int(self.headers.get("Content-Length", "0"))
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict):
                raise ValueError("request body must be a JSON object")
            return value

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            if parsed.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if parsed.path == "/api/pinned-memories":
                self._json(200, store.list_pinned_memories())
                return
            if parsed.path == "/api/memories/expiry":
                try:
                    if len(parsed.query) > 32_768 or re.search(
                        r"%(?![0-9A-Fa-f]{2})", parsed.query
                    ):
                        raise ValueError("到期筛选参数格式无效")
                    values = parse_qs(
                        parsed.query,
                        keep_blank_values=True,
                        strict_parsing=True,
                        max_num_fields=1_024,
                    )
                    if set(values) - {"status", "from", "to", "within"}:
                        raise ValueError("包含不支持的到期筛选参数")

                    def scalar(name: str, default: str | None = None) -> str | None:
                        items = values.get(name)
                        if items is None:
                            return default
                        if len(items) != 1:
                            raise ValueError(f"{name} 参数只能指定一次")
                        if not items[0]:
                            raise ValueError(f"{name} 参数不能为空")
                        return items[0]

                    status = scalar("status", "all")
                    if status not in {"upcoming", "expired", "all"}:
                        raise ValueError("status 必须是 upcoming、expired 或 all")

                    def optional_date(name: str) -> str | None:
                        value = scalar(name)
                        if value is None:
                            return None
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
                            raise ValueError(f"{name} 日期必须使用 YYYY-MM-DD 格式")
                        try:
                            return date.fromisoformat(value).isoformat()
                        except ValueError as error:
                            raise ValueError(f"{name} 日期无效") from error

                    after = optional_date("from")
                    before = optional_date("to")
                    if after is not None and before is not None and after > before:
                        raise ValueError("开始日期不能晚于结束日期")

                    raw_within = scalar("within")
                    within = None
                    if raw_within is not None:
                        if not raw_within.isascii() or not raw_within.isdigit():
                            raise ValueError("within 必须是非负整数")
                        within = int(raw_within)
                        if within > (date.max - date.today()).days:
                            raise ValueError("within 天数超出有效范围")

                    results = store.list_by_expiry(
                        status=status,
                        after=after,
                        before=before,
                        within=within,
                    )
                    self._json(200, {"results": results})
                except (ValueError, TypeError, OverflowError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error) or "无效的到期筛选请求"})
                return
            if parsed.path == "/api/memory-pack":
                try:
                    if len(parsed.query) > 32_768 or re.search(
                        r"%(?![0-9A-Fa-f]{2})", parsed.query
                    ):
                        raise ValueError("记忆包筛选参数格式无效")
                    values = parse_qs(
                        parsed.query,
                        keep_blank_values=True,
                        strict_parsing=True,
                        max_num_fields=100,
                    )
                    allowed = {
                        "keyword", "q", "tag", "source", "expires_from", "expires_to",
                        "limit", "format",
                    }
                    if set(values) - allowed:
                        raise ValueError("包含不支持的记忆包筛选参数")

                    def scalar(names: tuple[str, ...], default: str | None = None) -> str | None:
                        supplied = [name for name in names if name in values]
                        if len(supplied) > 1:
                            raise ValueError("关键词参数不能同时使用多个别名")
                        if not supplied:
                            return default
                        items = values[supplied[0]]
                        if len(items) != 1:
                            raise ValueError(f"{supplied[0]} 参数只能指定一次")
                        return items[0]

                    keyword = scalar(("keyword", "q"), "") or ""
                    tag = scalar(("tag",))
                    source = scalar(("source",))
                    if tag is not None and not tag.strip():
                        raise ValueError("tag 参数不能为空")
                    if source is not None and not source.strip():
                        raise ValueError("source 参数不能为空")

                    def optional_date(name: str) -> str | None:
                        value = scalar((name,))
                        if value is None:
                            return None
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
                            raise ValueError(f"{name} 日期必须使用 YYYY-MM-DD 格式")
                        try:
                            return date.fromisoformat(value).isoformat()
                        except ValueError as error:
                            raise ValueError(f"{name} 日期无效") from error

                    expires_from = optional_date("expires_from")
                    expires_to = optional_date("expires_to")
                    raw_limit = scalar(("limit",), "20")
                    if raw_limit is None or not raw_limit.isascii() or not raw_limit.isdigit():
                        raise ValueError("limit 必须是 1 到 500 之间的整数")
                    limit = int(raw_limit)
                    if not 1 <= limit <= 500:
                        raise ValueError("limit 必须是 1 到 500 之间的整数")
                    output_format = (scalar(("format",), "markdown") or "").casefold()
                    if output_format not in {"markdown", "json"}:
                        raise ValueError("format 必须是 markdown 或 json")

                    output = build_memory_context_pack(
                        store,
                        keyword=keyword,
                        tag=tag.strip() if tag is not None else None,
                        source=source.strip() if source is not None else None,
                        expires_from=expires_from,
                        expires_to=expires_to,
                        limit=limit,
                        output_format=output_format,
                    )
                    body = output.encode("utf-8")
                    if output_format == "json":
                        content_type = "application/json; charset=utf-8"
                        filename = "memory-context-pack.json"
                    else:
                        content_type = "text/markdown; charset=utf-8"
                        filename = "memory-context-pack.md"
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header(
                        "Content-Disposition",
                        f'attachment; filename="{filename}"; filename*=UTF-8\'\'{filename}',
                    )
                    self.end_headers()
                    self.wfile.write(body)
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error) or "记忆包筛选参数无效"})
                return
            if parsed.path == "/api/export":
                try:
                    if len(parsed.query) > 32_768 or re.search(
                        r"%(?![0-9A-Fa-f]{2})", parsed.query
                    ):
                        raise ValueError("导出参数格式无效")
                    values = parse_qs(
                        parsed.query,
                        keep_blank_values=True,
                        strict_parsing=True,
                        max_num_fields=1_024,
                    )
                    allowed = {
                        "q", "query", "tag", "after", "before", "id", "ids",
                        "format", "person", "project", "folder", "source", "basis", "date_basis",
                        "month", "day",
                    }
                    unknown = set(values) - allowed
                    if unknown:
                        raise ValueError("包含不支持的导出参数")

                    def scalar(names: tuple[str, ...], default: str | None = None) -> str | None:
                        supplied = [name for name in names if name in values]
                        if len(supplied) > 1:
                            raise ValueError("导出参数不能同时使用多个别名")
                        if not supplied:
                            return default
                        items = values[supplied[0]]
                        if len(items) != 1:
                            raise ValueError(f"{supplied[0]} 参数只能指定一次")
                        return items[0]

                    query = scalar(("q", "query"), "") or ""
                    output_format = (scalar(("format",), "markdown") or "").casefold()
                    if output_format not in {"markdown", "md", "json", "csv"}:
                        raise ValueError("导出格式必须是 markdown、json 或 csv")
                    if output_format == "md":
                        output_format = "markdown"

                    date_basis = (scalar(("basis", "date_basis"), "capture") or "").strip().casefold()
                    if date_basis not in {"capture", "occurrence"}:
                        raise ValueError("日期依据必须是 capture 或 occurrence")

                    tags: list[str] = []
                    for raw_tag in values.get("tag", []):
                        for part in re.split(r"[,，]", raw_tag):
                            tag = part.strip()
                            if not tag:
                                raise ValueError("标签不能为空")
                            if tag not in tags:
                                tags.append(tag)
                    if len(tags) > 100:
                        raise ValueError("导出标签不能超过 100 个")

                    def optional_text(name: str) -> str | None:
                        value = scalar((name,))
                        if value is None:
                            return None
                        value = value.strip()
                        if not value:
                            raise ValueError(f"{name} 参数不能为空")
                        return value

                    def optional_date(name: str) -> str | None:
                        value = scalar((name,))
                        if value is None:
                            return None
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
                            raise ValueError(f"{name} 日期必须使用 YYYY-MM-DD 格式")
                        try:
                            return date.fromisoformat(value).isoformat()
                        except ValueError as error:
                            raise ValueError(f"{name} 日期无效") from error

                    after = optional_date("after")
                    before = optional_date("before")
                    if after and before and after > before:
                        raise ValueError("开始日期不能晚于结束日期")
                    month = scalar(("month",))
                    month_range: tuple[str, str] | None = None
                    if month is not None:
                        if re.fullmatch(r"\d{4}-\d{2}", month) is None:
                            raise ValueError("month 参数必须使用 YYYY-MM 格式")
                        try:
                            year, month_number = map(int, month.split("-"))
                            month_start = date(year, month_number, 1)
                            month_end = date(
                                year, month_number,
                                calendar.monthrange(year, month_number)[1],
                            )
                        except ValueError as error:
                            raise ValueError("month 参数无效") from error
                        month_range = (month_start.isoformat(), month_end.isoformat())
                    day = optional_date("day")
                    if month_range:
                        after = max(filter(None, (after, month_range[0])), default=None)
                        before = min(filter(None, (before, month_range[1])), default=None)
                    if day:
                        after = max(filter(None, (after, day)), default=None)
                        before = min(filter(None, (before, day)), default=None)
                    person = optional_text("person")
                    project = optional_text("project")
                    folder = optional_text("folder")
                    source = optional_text("source")

                    requested_ids: list[int] | None = None
                    if "id" in values or "ids" in values:
                        requested_ids = []
                        for name in ("id", "ids"):
                            for raw_value in values.get(name, []):
                                for part in raw_value.split(","):
                                    value = part.strip()
                                    if not re.fullmatch(r"[0-9]{1,19}", value):
                                        raise ValueError("记忆编号必须是正整数")
                                    memory_id = int(value)
                                    if not 1 <= memory_id <= 9_223_372_036_854_775_807:
                                        raise ValueError("记忆编号超出有效范围")
                                    if memory_id not in requested_ids:
                                        requested_ids.append(memory_id)
                        if not requested_ids:
                            raise ValueError("至少需要一个记忆编号")
                        if len(requested_ids) > 500:
                            raise ValueError("一次最多导出 500 条记忆")

                    records = export_memories(
                        store,
                        query=query,
                        tags=tags,
                        after=after,
                        before=before,
                        ids=requested_ids,
                        person=person,
                        project=project,
                        folder=folder,
                        source=source,
                        date_basis=date_basis,
                    )
                    if output_format == "json":
                        output = render_export_json(records)
                        content_type = "application/json; charset=utf-8"
                        filename = "memory-export.json"
                    elif output_format == "csv":
                        output = _render_export_csv(records)
                        content_type = "text/csv; charset=utf-8"
                        filename = "memory-export.csv"
                    else:
                        output = render_export_markdown(records)
                        content_type = "text/markdown; charset=utf-8"
                        filename = "memory-export.md"
                    body = output.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("X-Memory-Export-Count", str(len(records)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header(
                        "Content-Disposition",
                        f'attachment; filename="{filename}"; filename*=UTF-8\'\'{filename}',
                    )
                    self.end_headers()
                    self.wfile.write(body)
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error) or "导出参数无效"})
                return
            if parsed.path == "/topic-digests":
                values = parse_qs(parsed.query)
                query = values.get("q", [""])[0]
                try:
                    digests = (
                        topic_digests.search(query, limit=50)
                        if query.strip()
                        else topic_digests.list(limit=50)
                    )
                    self._send(
                        200,
                        _topic_digest_list_page(query, digests),
                        "text/html; charset=utf-8",
                    )
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._send(400, str(error), "text/plain; charset=utf-8")
                return
            if parsed.path.startswith("/topic-digests/"):
                digest_id = unquote(parsed.path.removeprefix("/topic-digests/"))
                digest = topic_digests.get(digest_id)
                if digest is None:
                    self._send(404, "找不到主题摘要", "text/plain; charset=utf-8")
                else:
                    self._send(
                        200,
                        _topic_digest_detail_page(digest),
                        "text/html; charset=utf-8",
                    )
                return
            if parsed.path == "/voice-capture":
                self._send(200, _VOICE_CAPTURE_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path.startswith("/voice-audio/"):
                audio_name = unquote(parsed.path.removeprefix("/voice-audio/"))
                audio_path = stored_audio_path(store.db_path, audio_name)
                if audio_path is None:
                    self._send(404, "找不到语音文件", "text/plain; charset=utf-8")
                    return
                content_type = mimetypes.guess_type(audio_path.name)[0] or "application/octet-stream"
                self._audio(audio_path, content_type)
                return
            if parsed.path == "/memory-map":
                self._send(200, _MEMORY_MAP_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path.startswith("/api/memory-map/"):
                parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
                if len(parts) != 4:
                    self._json(404, {"error": "找不到这组记忆关系"})
                    return
                values = parse_qs(parsed.query)
                try:
                    result = memory_map.expand(
                        parts[2], parts[3], limit=int(values.get("limit", ["30"])[0])
                    )
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error) or "无法读取本地记忆关系"})
                    return
                self._json(200 if result is not None else 404,
                           result if result is not None else {"error": "找不到这组记忆关系"})
                return
            if parsed.path == "/today-review":
                self._send(200, _TODAY_REVIEW_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/daily-review":
                self._send(200, _DAILY_REVIEW_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/weekly-review":
                self._send(200, _WEEKLY_REVIEW_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/on-this-day":
                self._send(200, _ON_THIS_DAY_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/capture":
                self._send(200, _CAPTURE_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/timeline":
                self._send(200, _TIMELINE_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/weekly-digest":
                self._send(200, _WEEKLY_DIGEST_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/inbox":
                self._send(200, _INBOX_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/review":
                self._send(200, _REVIEW_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/reading-queue":
                self._send(200, _READING_QUEUE_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/duplicates":
                self._send(200, _DUPLICATES_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/people" or (
                parsed.path.startswith("/people/")
                and parsed.path.removeprefix("/people/").isdigit()
            ):
                self._send(200, _PEOPLE_PAGE, "text/html; charset=utf-8")
                return
            if parsed.path == "/project-packs":
                self._send(200, _PROJECT_PACKS_PAGE, "text/html; charset=utf-8")
                return
            collection_path = parsed.path.removeprefix("/collections/")
            if parsed.path.startswith("/collections/") and collection_path.isdigit():
                collection = smart_collections.get(int(collection_path))
                if collection is None:
                    self._send(404, "找不到智能集合", "text/plain; charset=utf-8")
                    return
                page = _PAGE.replace(
                    "<h1>个人记忆库</h1>",
                    f"<h1>智能集合：{html.escape(collection['name'])}</h1>",
                )
                self._send(200, page, "text/html; charset=utf-8")
                return
            if parsed.path == "/api/smart-collections":
                self._json(200, smart_collections.list())
                return
            if parsed.path.startswith("/api/smart-collections/"):
                collection_id = parsed.path.removeprefix("/api/smart-collections/")
                collection = (
                    smart_collections.get(int(collection_id))
                    if collection_id.isdigit()
                    else None
                )
                self._json(
                    200 if collection is not None else 404,
                    collection if collection is not None else {"error": "找不到智能集合"},
                )
                return
            if parsed.path == "/api/project-packs":
                self._json(200, project_packs.list())
                return
            if parsed.path == "/api/topic-digests":
                values = parse_qs(parsed.query)
                query = values.get("q", [""])[0]
                try:
                    limit = int(values.get("limit", ["50"])[0])
                    digests = (
                        topic_digests.search(query, limit=limit)
                        if query.strip()
                        else topic_digests.list(limit=limit)
                    )
                    self._json(200, digests)
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path.startswith("/api/topic-digests/"):
                digest_id = unquote(parsed.path.removeprefix("/api/topic-digests/"))
                digest = topic_digests.get(digest_id)
                self._json(
                    200 if digest is not None else 404,
                    digest if digest is not None else {"error": "找不到主题摘要"},
                )
                return
            if parsed.path.startswith("/api/project-packs/"):
                parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
                if len(parts) >= 3:
                    pack_id = parts[2]
                    try:
                        if len(parts) == 4 and parts[3] == "download.zip":
                            pack = project_packs.get(pack_id)
                            self._bytes(
                                200,
                                project_packs.export_zip(pack_id),
                                "application/zip",
                                download_name=str(pack["id"]),
                            )
                        elif len(parts) == 3:
                            self._json(200, project_packs.get(pack_id))
                        else:
                            self._json(404, {"error": "找不到项目资料包"})
                    except ValueError as error:
                        self._json(404, {"error": str(error)})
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
                    limit = int(values.get("limit", ["100"])[0])
                    if parsed.path == "/api/inbox" and "status" in values:
                        items = inbox_store.list_items(
                            status=values["status"][0], limit=limit
                        )
                    else:
                        items = inbox_store.review(
                            on=values.get("date", ["today"])[0], limit=limit
                        )
                    self._json(200, items)
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/inbox/summary":
                values = parse_qs(parsed.query)
                try:
                    self._json(
                        200,
                        inbox_store.summary(limit=int(values.get("limit", ["3"])[0])),
                    )
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path.startswith("/api/inbox/"):
                item_id = parsed.path.removeprefix("/api/inbox/")
                item = inbox_store.get(item_id)
                self._json(200 if item is not None else 404, item or {"error": "Inbox item not found"})
                return
            if parsed.path == "/api/review-cards/today":
                try:
                    self._json(200, {
                        "cards": review_cards.due(),
                        "due_count": review_cards.count_due(),
                        "next_due_on": review_cards.next_due_on(),
                    })
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/reading-queue":
                values = parse_qs(parsed.query)
                status = values.get("status", [None])[0]
                try:
                    self._json(200, reading_queue.list(status=status))
                except ValueError as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path.startswith("/api/reading-queue/"):
                memory_id = unquote(parsed.path.removeprefix("/api/reading-queue/"))
                item = reading_queue.get(memory_id)
                self._json(200 if item is not None else 404,
                           item if item is not None else {"error": "该记忆尚未加入待读清单"})
                return
            if parsed.path == "/api/review-card-tags":
                self._json(200, review_cards.tags())
                return
            if parsed.path == "/api/review-cards":
                values = parse_qs(parsed.query)
                note_id = values.get("note_id", [None])[0]
                tag = values.get("tag", [None])[0]
                try:
                    if note_id is not None:
                        cards = review_cards.for_note(int(note_id), tag=tag)
                    else:
                        status = values.get("status", ["all"])[0]
                        cards = review_cards.list(status=status, tag=tag)
                    self._json(200, cards)
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path.startswith("/api/review-cards/"):
                card_id = parsed.path.removeprefix("/api/review-cards/")
                if card_id.isdigit():
                    card = review_cards.get(int(card_id))
                    self._json(200 if card is not None else 404,
                               card if card is not None else {"error": "找不到复习卡"})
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
            if parsed.path == "/api/duplicates":
                values = parse_qs(parsed.query)
                try:
                    self._json(200, find_groups(
                        store,
                        query=values.get("q", [""])[0],
                        tag=values.get("tag", [""])[0],
                    ))
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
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
            if parsed.path == "/api/weekly-digest":
                values = parse_qs(parsed.query)
                try:
                    digest = generate_weekly_digest(
                        store,
                        after=values.get("after", [None])[0],
                        before=values.get("before", [None])[0],
                        record_type=values.get("type", ["all"])[0],
                        tags=values.get("tag", []),
                        include_all_types=values.get("all_memory") == ["1"],
                    )
                    markdown = render_markdown(digest)
                    if values.get("format") == ["markdown"]:
                        self._send(200, markdown, "text/markdown; charset=utf-8")
                    else:
                        self._json(200, {**digest, "entries": digest["items"], "markdown": markdown})
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/weekly-reports":
                values = parse_qs(parsed.query)
                try:
                    report = get_weekly_report(
                        store,
                        after=values.get("after", [None])[0],
                        before=values.get("before", [None])[0],
                    )
                    self._json(200, {"report": report})
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/daily-review":
                values = parse_qs(parsed.query)
                selected_date = values.get("date", [date.today().isoformat()])[0]
                query = values.get("q", [""])[0]
                try:
                    self._json(200, daily_entries(store, selected_date, query))
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/daily-review/today":
                values = parse_qs(parsed.query)
                selected_date = values.get("date", [None])[0]
                try:
                    self._json(200, get_today_review(store, selected_date))
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/weekly-review":
                values = parse_qs(parsed.query)
                selected_week = values.get("week_start", [date.today().isoformat()])[0]
                try:
                    review = weekly_review(store, selected_week)
                    if values.get("format") == ["markdown"]:
                        self._send(
                            200,
                            render_weekly_review_markdown(review),
                            "text/markdown; charset=utf-8",
                            download_name="weekly-review.md",
                        )
                    else:
                        self._json(200, review)
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/on-this-day":
                values = parse_qs(parsed.query)
                try:
                    review = on_this_day_review(
                        store,
                        values.get("date", [None])[0],
                        mode=values.get("mode", ["day"])[0],
                        tags=values.get("tag", []),
                        timezone_name=values.get("timezone", [None])[0],
                    )
                    self._json(200, review)
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path == "/api/context-cards/search":
                try:
                    if len(parsed.query) > 32_768 or re.search(
                        r"%(?![0-9A-Fa-f]{2})", parsed.query
                    ):
                        raise ValueError("搜索参数格式无效")
                    values = parse_qs(
                        parsed.query,
                        keep_blank_values=True,
                        strict_parsing=True,
                        max_num_fields=32,
                    )
                    if set(values) - {"q", "limit"}:
                        raise ValueError("包含不支持的上下文卡片搜索参数")
                    if len(values.get("q", [])) != 1:
                        raise ValueError("搜索词 q 必须指定一次")
                    if len(values.get("limit", ["20"])) != 1:
                        raise ValueError("搜索数量 limit 只能指定一次")
                    query = values["q"][0].strip()
                    if not query:
                        raise ValueError("请输入搜索词")
                    limit = int(values.get("limit", ["20"])[0])
                    self._json(200, {"query": query, "results": store.search(query, limit=limit)})
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path in {"/api/search", "/api/timeline"}:
                values = parse_qs(parsed.query)
                query = values.get("q", values.get("query", values.get("text", [""])))[0]
                try:
                    if parsed.path == "/api/timeline":
                        # Keep blank date values here so ``?date=`` is rejected
                        # instead of being treated as an omitted filter.
                        timeline_values = parse_qs(parsed.query, keep_blank_values=True)
                        date_values = timeline_values.get("date", [])
                        timeline_basis = values.get(
                            "basis", values.get("date_basis", ["capture"])
                        )[0]
                        timeline_after = values.get("after", values.get("from", [None]))[0]
                        timeline_before = values.get("before", values.get("to", [None]))[0]
                        timezone_name = values.get("timezone", [None])[0]
                        date_ranges = values.get("range", [])
                        if len(date_values) > 1:
                            raise ValueError("date 参数只能指定一次")
                        if date_values:
                            timeline_date = date_values[0]
                            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", timeline_date):
                                raise ValueError("date 参数必须使用 YYYY-MM-DD 格式")
                            try:
                                timeline_date = date.fromisoformat(timeline_date).isoformat()
                            except ValueError as error:
                                raise ValueError("date 参数必须使用 YYYY-MM-DD 格式") from error
                            if (
                                "range" in timeline_values
                                or "after" in timeline_values
                                or "before" in timeline_values
                                or "from" in timeline_values
                                or "to" in timeline_values
                            ):
                                raise ValueError("date 参数不能与 range、after 或 before 同时使用")
                            timeline_after = timeline_date
                            timeline_before = timeline_date
                        if len(date_ranges) > 1:
                            raise ValueError("日期范围预设只能指定一次")
                        if date_ranges:
                            date_range = date_ranges[0]
                            if date_range not in {"today", "last-seven-days"}:
                                raise ValueError("日期范围预设必须是 today 或 last-seven-days")
                            if timeline_after is not None or timeline_before is not None:
                                raise ValueError("日期范围预设不能与 after 或 before 日期边界同时使用")
                            normalized_basis = timeline_basis.strip().casefold()
                            if normalized_basis not in {"capture", "captured"}:
                                raise ValueError("日期范围预设必须使用 capture 日期依据")
                            try:
                                local_today = (
                                    datetime.now(ZoneInfo(timezone_name)).date()
                                    if timezone_name is not None
                                    else date.today()
                                )
                            except (TypeError, ValueError, ZoneInfoNotFoundError) as error:
                                raise ValueError("时区必须是有效的 IANA 时区名称") from error
                            timeline_before = local_today.isoformat()
                            timeline_after = (
                                local_today.isoformat()
                                if date_range == "today"
                                else (local_today - timedelta(days=6)).isoformat()
                            )
                        timeline_tags = []
                        for raw_tag in values.get("tag", []):
                            for part in re.split(r"[,，]", raw_tag):
                                tag = part.strip()
                                if tag and tag not in timeline_tags:
                                    timeline_tags.append(tag)
                        timeline = store.timeline(
                            query,
                            tags=timeline_tags,
                            person=values.get("person", [None])[0],
                            project=values.get("project", [None])[0],
                            source=values.get("source", [None])[0],
                            after=timeline_after,
                            before=timeline_before,
                            basis=timeline_basis,
                            timezone_name=timezone_name,
                        )
                        timeline["groups"] = [
                            {**group, "results": list(reversed(group["results"]))}
                            for group in reversed(timeline["groups"])
                        ]
                        for group in timeline["groups"]:
                            for record in group["results"]:
                                _add_source_context_action(record)
                                record.setdefault(
                                    "source_action",
                                    {"label": "打开来源记录", "href": f"/records/{record['id']}"},
                                )
                        if not timeline["groups"]:
                            timeline["message"] = (
                                "没有找到符合所选标签及其他搜索条件的记忆。"
                                if timeline_tags
                                else "没有找到符合搜索条件的记忆。"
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
                        "folder": values.get("folder", [None])[0],
                        "source": values.get("source", [None])[0],
                    }
                    if values.get("timeline") == ["1"]:
                        timeline = store.search_timeline(query, **options)
                        for group in timeline["groups"]:
                            for record in group["results"]:
                                _add_source_context_action(record)
                        if not timeline["groups"]:
                            timeline["message"] = (
                                "没有找到符合所选标签及其他搜索条件的记忆。"
                                if options["tags"]
                                else "没有找到符合搜索条件的记忆。"
                            )
                        self._json(200, timeline)
                    else:
                        results = store.search(query, **options)
                        for record in results:
                            _add_source_context_action(record)
                        response = {"query": query, "results": results}
                        if not results:
                            response["message"] = (
                                "没有找到符合所选标签及其他搜索条件的记忆。"
                                if options["tags"]
                                else "没有找到符合搜索条件的记忆。"
                            )
                        self._json(200, response)
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            parts = parsed.path.strip("/").split("/")
            if (
                len(parts) == 4
                and parts[:2] == ["api", "memories"]
                and parts[3] == "source-context"
            ):
                values = parse_qs(parsed.query, keep_blank_values=True)
                try:
                    raw_limits = values.get("limit")
                    if raw_limits is None:
                        limit = None
                    elif len(raw_limits) != 1:
                        raise ValueError("展示数量只能指定一次")
                    elif not raw_limits[0].isascii() or not raw_limits[0].isdigit():
                        raise ValueError("展示数量必须是 1 到 500 之间的整数")
                    else:
                        limit = int(raw_limits[0])
                    context = store.source_context(unquote(parts[2]), limit=limit)
                    if context is None:
                        self._json(404, {"error": "找不到记忆"})
                    elif context.get("source_field") is None or context.get("source_value") is None:
                        self._json(
                            200,
                            {
                                **context,
                                "message": "该记忆没有来源信息，无法查找同源记录。",
                            },
                        )
                    else:
                        self._json(200, context)
                except (ValueError, TypeError) as error:
                    self._json(400, {"error": str(error)})
                return
            if len(parts) == 4 and parts[:2] == ["api", "records"] and parts[3] == "version-diff":
                raw_memory_id = unquote(parts[2])
                try:
                    def version_id(value: str, name: str) -> int:
                        if re.fullmatch(r"[0-9]+", value) is None:
                            raise ValueError(f"{name} 必须是正整数")
                        try:
                            identifier = int(value)
                        except ValueError as error:
                            raise ValueError(f"{name} 必须是正整数") from error
                        if not 0 < identifier <= 9_223_372_036_854_775_807:
                            raise ValueError(f"{name} 必须是 SQLite 支持的正整数编号")
                        return identifier

                    memory_id = version_id(raw_memory_id, "记忆编号")
                    if len(parsed.query) > 32_768 or re.search(
                        r"%(?![0-9A-Fa-f]{2})", parsed.query
                    ):
                        raise ValueError("版本对比参数格式无效")
                    try:
                        values = parse_qs(
                            parsed.query,
                            keep_blank_values=True,
                            strict_parsing=True,
                            max_num_fields=8,
                        )
                    except ValueError as error:
                        raise ValueError("版本对比参数格式无效") from error
                    if set(values) - {"before", "after"}:
                        raise ValueError("包含不支持的版本对比参数")
                    if set(values) != {"before", "after"}:
                        raise ValueError("before 和 after 参数均为必需")

                    for name in ("before", "after"):
                        if len(values[name]) != 1:
                            raise ValueError(f"{name} 参数只能指定一次")

                    before_id = version_id(values["before"][0], "before")
                    after_id = version_id(values["after"][0], "after")
                except ValueError as error:
                    self._json(400, {"error": str(error) or "版本对比参数无效"})
                    return

                history = store.version_history(memory_id)
                if not history:
                    self._json(404, {"error": "找不到记忆"})
                    return

                version_ids = {int(version["id"]) for version in history}
                for selected_id in (before_id, after_id):
                    if selected_id not in version_ids:
                        if store.get(selected_id) is None:
                            self._json(404, {"error": f"找不到版本 #{selected_id}"})
                        else:
                            self._json(
                                400,
                                {
                                    "error": (
                                        f"版本 #{selected_id} 不属于指定记忆 #{memory_id}，"
                                        "只能比较同一条记忆更正链中的版本。"
                                    )
                                },
                            )
                        return

                try:
                    result = store.version_diff(before_id, after_id)
                except ValueError as error:
                    self._json(400, {"error": str(error)})
                    return
                if result is None:
                    self._json(404, {"error": "找不到要比较的记忆版本"})
                    return
                result["memory_id"] = memory_id
                if not result["changed"]:
                    result["message"] = "两个版本的正文相同，没有差异。"
                self._json(200, result)
                return
            if len(parts) == 4 and parts[:2] == ["api", "records"] and parts[3] == "knowledge-graph":
                memory_id = unquote(parts[2])
                record = store.get(memory_id)
                if record is None:
                    self._json(404, {"error": "找不到记忆"})
                    return
                try:
                    if len(parsed.query) > 32_768 or re.search(
                        r"%(?![0-9A-Fa-f]{2})", parsed.query
                    ):
                        raise ValueError("图浏览参数格式无效")
                    values = parse_qs(
                        parsed.query,
                        keep_blank_values=True,
                        strict_parsing=True,
                        max_num_fields=1,
                    )
                    if set(values) - {"depth"}:
                        raise ValueError("包含不支持的图浏览参数")
                    depth_values = values.get("depth")
                    if depth_values is None:
                        depth = 2
                    elif len(depth_values) != 1 or not depth_values[0]:
                        raise ValueError("depth 参数只能指定一次且不能为空")
                    elif re.fullmatch(r"[0-9]+", depth_values[0]) is None:
                        raise ValueError("depth 必须是正整数")
                    else:
                        depth = int(depth_values[0])
                    memories = store.browse_knowledge_links(memory_id, depth=depth)
                    self._json(
                        200,
                        {
                            "start": {
                                "id": record["id"],
                                "title": record.get("title"),
                            },
                            "depth": depth,
                            "memories": memories,
                        },
                    )
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if len(parts) == 4 and parts[:2] == ["api", "records"] and parts[3] == "knowledge-links":
                memory_id = unquote(parts[2])
                record = store.get(memory_id)
                if record is None:
                    self._json(404, {"error": "找不到记忆"})
                else:
                    try:
                        self._json(200, {"links": store.list_knowledge_links(memory_id)})
                    except (ValueError, TypeError, sqlite3.Error) as error:
                        self._json(400, {"error": str(error)})
                return
            if len(parts) == 4 and parts[:2] == ["api", "records"] and parts[3] == "related-memories":
                memory_id = unquote(parts[2])
                if store.get(memory_id) is None:
                    self._json(404, {"error": "找不到记忆"})
                    return
                try:
                    self._json(200, {"results": related_memories.list_for(memory_id)})
                except (ValueError, TypeError, sqlite3.Error) as error:
                    self._json(400, {"error": str(error)})
                return
            if parsed.path.startswith("/api/records/"):
                record = store.get(parsed.path.removeprefix("/api/records/"))
                self._json(200 if record is not None else 404, record or {"error": "Record not found"})
                return
            self._json(404, {"error": "Not found"})

        def do_POST(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            parts = parsed.path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["api", "records"] and parts[3] == "tags":
                try:
                    payload = self._body_json()
                    tags = payload.get("tags")
                    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                        raise ValueError("标签必须是文本列表")
                    memory = store.add_tags(unquote(parts[2]), tags)
                    self._json(
                        200 if memory is not None else 404,
                        memory if memory is not None else {"error": "找不到记忆"},
                    )
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无法添加记忆标签"})
                return
            if len(parts) == 4 and parts[:2] == ["api", "records"] and parts[3] == "pin":
                memory = store.pin_memory(unquote(parts[2]))
                self._json(200 if memory is not None else 404,
                           memory if memory is not None else {"error": "找不到记忆"})
                return
            if parsed.path in {"/api/context-cards/preview", "/api/context-cards/export"}:
                try:
                    payload = self._body_json()
                    if parsed.path.endswith("/export"):
                        if payload.keys() - {"preview_token", "confirmed"}:
                            raise ValueError("导出只接受预览凭据和明确确认")
                        if payload.get("confirmed") is not True:
                            raise ValueError("请先预览完整卡片并明确确认导出")
                        token = payload.get("preview_token")
                        if not isinstance(token, str) or not token:
                            raise ValueError("请先预览完整卡片再确认导出")
                        now = time.monotonic()
                        for key, preview in list(pending_context_cards.items()):
                            if preview[0] <= now:
                                del pending_context_cards[key]
                        pending = pending_context_cards.pop(token, None)
                        if pending is None:
                            raise ValueError("预览不存在或已过期，请重新生成预览")
                        _, memory_ids, title, preview_markdown = pending
                        markdown = build_context_card(store, memory_ids, title=title)
                        if markdown != preview_markdown:
                            raise ValueError("预览内容已变化，请重新生成预览并确认")
                        self._send(200, markdown, "text/markdown; charset=utf-8")
                    else:
                        if payload.keys() - {"memory_ids", "title"}:
                            raise ValueError("预览只接受标题和记忆编号")
                        title = payload.get("title", "精选记忆上下文卡片")
                        if not isinstance(title, str):
                            raise ValueError("上下文卡片标题必须是文本")
                        raw_ids = payload.get("memory_ids")
                        if not isinstance(raw_ids, list):
                            raise ValueError("记忆编号必须是列表")
                        memory_ids: list[int] = []
                        for value in raw_ids:
                            if isinstance(value, bool):
                                raise ValueError("记忆编号必须是正整数")
                            if isinstance(value, int):
                                memory_id = value
                            elif isinstance(value, str) and value.isascii() and value.isdigit():
                                memory_id = int(value)
                            else:
                                raise ValueError("记忆编号必须是正整数")
                            if memory_id < 1:
                                raise ValueError("记忆编号必须是正整数")
                            if memory_id not in memory_ids:
                                memory_ids.append(memory_id)

                        markdown = build_context_card(store, memory_ids, title=title)
                        now = time.monotonic()
                        for key, preview in list(pending_context_cards.items()):
                            if preview[0] <= now:
                                del pending_context_cards[key]
                        token = secrets.token_urlsafe(24)
                        pending_context_cards[token] = (
                            now + _CONTEXT_CARD_PREVIEW_TTL_SECONDS,
                            tuple(memory_ids),
                            title,
                            markdown,
                        )
                        self._json(
                            200,
                            {
                                "memory_ids": memory_ids,
                                "title": title,
                                "markdown": markdown,
                                "preview_token": token,
                            },
                        )
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的上下文卡片请求"})
                return
            if parsed.path == "/api/weekly-reports":
                try:
                    payload = self._body_json()
                    after = payload.get("after")
                    before = payload.get("before")
                    title = payload.get("title")
                    content = payload.get("content")
                    memory_ids = payload.get("memory_ids", [])
                    if not isinstance(after, str) or not isinstance(before, str):
                        raise ValueError("周报开始和结束日期必须使用 YYYY-MM-DD 格式")
                    if title is not None and not isinstance(title, str):
                        raise ValueError("周报标题必须是文本")
                    if not isinstance(content, str):
                        raise ValueError("周报内容必须是文本")
                    if not isinstance(memory_ids, list) or not all(
                        isinstance(memory_id, int) and not isinstance(memory_id, bool)
                        for memory_id in memory_ids
                    ):
                        raise ValueError("memory_ids 必须是整数列表")
                    report = save_weekly_report(
                        store,
                        after=after,
                        before=before,
                        title=title,
                        content=content,
                        memory_ids=memory_ids,
                    )
                    self._json(200, report)
                except ValueError as error:
                    self._json(400, {"error": str(error)})
                except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的周报保存请求"})
                return
            if parsed.path == "/api/topic-digests":
                try:
                    payload = self._body_json()
                    title = payload.get("title", "主题摘要")
                    if not isinstance(title, str):
                        raise ValueError("摘要标题必须是文本")
                    raw_ids = payload.get("memory_ids", [])
                    if not isinstance(raw_ids, list):
                        raise ValueError("引用记忆编号必须是列表")

                    memory_ids = []
                    for value in raw_ids:
                        if isinstance(value, bool):
                            raise ValueError("记忆编号必须是正整数")
                        if isinstance(value, int):
                            memory_id = value
                        elif isinstance(value, str) and value.isascii() and value.isdigit():
                            memory_id = int(value)
                        else:
                            raise ValueError("记忆编号必须是正整数")
                        if memory_id < 1:
                            raise ValueError("记忆编号必须是正整数")
                        if memory_id not in memory_ids:
                            memory_ids.append(memory_id)

                    memories = []
                    for memory_id in memory_ids:
                        memory = store.get(memory_id)
                        if memory is None:
                            raise ValueError(f"找不到记忆 #{memory_id}")
                        memories.append(memory)
                    memories.sort(key=_topic_memory_sort_key)
                    ordered_ids = [int(memory["id"]) for memory in memories]

                    body = payload.get("body")
                    if body is None:
                        body = _topic_digest_draft(title, memories)
                    if not isinstance(body, str):
                        raise ValueError("摘要正文必须是文本")
                    digest = topic_digests.create(title, body, ordered_ids)
                    self._json(201, digest)
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的主题摘要请求"})
                return
            if parsed.path == "/api/voice-capture/transcribe":
                audio_path = None
                try:
                    content_type = self.headers.get("Content-Type", "")
                    length = int(self.headers.get("Content-Length", "0"))
                    if length <= 0:
                        raise ValueError("请上传语音文件")
                    if length > _MAX_VOICE_UPLOAD_BYTES + 64 * 1024:
                        raise ValueError("语音文件最大支持 25 MiB")
                    request_body = self.rfile.read(length)
                    if len(request_body) != length:
                        raise ValueError("上传数据不完整")
                    message = BytesParser(policy=policy.default).parsebytes(
                        b"Content-Type: " + content_type.encode("utf-8")
                        + b"\r\nMIME-Version: 1.0\r\n\r\n"
                        + request_body
                    )
                    if not message.is_multipart():
                        raise ValueError("请上传语音文件")
                    audio_data = None
                    filename = ""
                    for part in message.iter_parts():
                        if part.get_param("name", header="content-disposition") == "audio":
                            audio_data = part.get_payload(decode=True)
                            filename = part.get_filename() or ""
                            break
                    if audio_data is None:
                        raise ValueError("请上传语音文件")
                    audio_name, audio_path, _ = save_audio(audio_data, filename, store.db_path)
                    transcript = transcribe_audio(audio_path)
                    self._json(200, {"transcript": transcript, "audio_name": audio_name})
                except (ValueError, RuntimeError, OSError, TypeError) as error:
                    if audio_path is not None:
                        audio_path.unlink(missing_ok=True)
                    self._json(400, {"error": str(error) or "无法转写语音"})
                return
            if parsed.path == "/api/voice-capture/save":
                try:
                    payload = self._body_json()
                    audio_name = payload.get("audio_name")
                    transcript = payload.get("transcript")
                    title = payload.get("title")
                    tags = payload.get("tags", [])
                    if not isinstance(audio_name, str) or stored_audio_path(store.db_path, audio_name) is None:
                        raise ValueError("找不到已上传的语音文件")
                    if not isinstance(transcript, str) or not transcript.strip():
                        raise ValueError("转写文本不能为空")
                    if not isinstance(title, str):
                        raise ValueError("标题必须是文本")
                    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                        raise ValueError("标签必须是文本列表")
                    record = store.add(
                        transcript,
                        title=title,
                        tags=tags,
                        source_url=f"/voice-audio/{audio_name}",
                    )
                    self._json(201, record)
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无法保存语音记忆"})
                return
            if parsed.path == "/api/smart-collections":
                try:
                    payload = self._body_json()
                    collection = smart_collections.create(
                        payload.get("name"), payload.get("filters", {})
                    )
                    self._json(201, collection)
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的智能集合请求"})
                return
            if parsed.path == "/api/markdown-bundle":
                try:
                    payload = self._body_json()
                    ids = payload.get("ids")
                    if not isinstance(ids, list) or not ids or not all(
                        isinstance(memory_id, int)
                        and not isinstance(memory_id, bool)
                        and memory_id > 0
                        for memory_id in ids
                    ):
                        raise ValueError("ids 必须是非空正整数列表")
                    if len(set(ids)) != len(ids):
                        raise ValueError("ids 不能重复")
                    title = payload.get("title", "个人记忆知识包")
                    if not isinstance(title, str):
                        raise ValueError("知识包标题必须是文本")
                    raw_notes = payload.get("notes", {})
                    if not isinstance(raw_notes, dict) or not all(
                        isinstance(note, str) for note in raw_notes.values()
                    ):
                        raise ValueError("notes 必须是文本备注映射")

                    memories = []
                    notes: dict[int, str] = {}
                    for memory_id in ids:
                        memory = store.get(memory_id)
                        if memory is None:
                            self._json(404, {"error": f"找不到记忆 #{memory_id}"})
                            return
                        memories.append(memory)
                        note = raw_notes.get(str(memory_id), raw_notes.get(memory_id))
                        if note:
                            notes[memory_id] = note

                    markdown = render_bundle(memories, notes=notes, title=title)
                    body = markdown.encode("utf-8")
                    filename_title = " ".join(title.splitlines()).strip() or "个人记忆知识包"
                    filename_title = filename_title.replace("/", "-").replace("\\", "-")
                    filename = quote(f"{filename_title}.md", safe="")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.send_header(
                        "Content-Disposition",
                        f"attachment; filename=\"memory-bundle.md\"; filename*=UTF-8''{filename}",
                    )
                    self.end_headers()
                    self.wfile.write(body)
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的 Markdown 知识包请求"})
                return
            if parsed.path == "/api/reading-queue":
                try:
                    payload = self._body_json()
                    memory_id = payload.get("memory_id")
                    if not isinstance(memory_id, int) or isinstance(memory_id, bool):
                        raise ValueError("memory_id 必须是整数")
                    if store.get(memory_id) is None:
                        self._json(404, {"error": "找不到该记忆"})
                        return
                    self._json(200, reading_queue.add(memory_id))
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的待读清单请求"})
                return
            if parsed.path in {"/api/duplicates/merge", "/api/duplicates/keep"}:
                try:
                    payload = self._body_json()
                    if parsed.path.endswith("/merge"):
                        keep_id = payload.get("keep_id")
                        merge_ids = payload.get("merge_ids")
                        content = payload.get("content")
                        if not isinstance(keep_id, int) or isinstance(keep_id, bool):
                            raise ValueError("keep_id 必须是整数")
                        if not isinstance(merge_ids, list) or not merge_ids or not all(
                            isinstance(record_id, int) and not isinstance(record_id, bool)
                            for record_id in merge_ids
                        ):
                            raise ValueError("merge_ids 必须是非空整数列表")
                        if keep_id in merge_ids or len(set(merge_ids)) != len(merge_ids):
                            raise ValueError("合并条目编号不能重复，也不能包含保留条目")
                        if not isinstance(content, str) or not content.strip():
                            raise ValueError("合并正文不能为空")
                        result = merge_records(store, keep_id, merge_ids, content)
                        self._json(200, result)
                    else:
                        ids = payload.get("ids")
                        if not isinstance(ids, list) or len(ids) < 2 or not all(
                            isinstance(record_id, int) and not isinstance(record_id, bool)
                            for record_id in ids
                        ):
                            raise ValueError("ids 必须是至少包含两个整数的列表")
                        if len(set(ids)) != len(ids):
                            raise ValueError("ids 不能重复")
                        self._json(200, mark_kept(store, ids))
                except ValueError as error:
                    message = str(error)
                    self._json(404 if "不存在" in message or "找不到" in message else 400,
                               {"error": message})
                except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的相似记忆请求"})
                return
            if parsed.path == "/api/project-packs" or parsed.path.startswith("/api/project-packs/"):
                try:
                    payload = self._body_json()
                    parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
                    if parsed.path == "/api/project-packs":
                        name = payload.get("name")
                        description = payload.get("description", "")
                        if not isinstance(name, str) or not isinstance(description, str):
                            raise ValueError("项目名称和简介必须是文本")
                        self._json(201, project_packs.create(name, description))
                        return
                    if len(parts) != 4 or not parts[2].isdigit():
                        self._json(404, {"error": "找不到项目资料包"})
                        return
                    pack_id, action = int(parts[2]), parts[3]
                    if action == "memories":
                        memory_id = payload.get("memory_id")
                        if not isinstance(memory_id, int) or isinstance(memory_id, bool):
                            raise ValueError("memory_id 必须是整数")
                        self._json(201, project_packs.add_memory(pack_id, memory_id))
                    elif action == "order":
                        reference_ids = payload.get("reference_ids")
                        if not isinstance(reference_ids, list) or not all(
                            isinstance(reference_id, int) and not isinstance(reference_id, bool)
                            for reference_id in reference_ids
                        ):
                            raise ValueError("reference_ids 必须是整数列表")
                        self._json(200, project_packs.reorder(pack_id, reference_ids))
                    else:
                        self._json(404, {"error": "找不到项目资料包操作"})
                        return
                except ValueError as error:
                    message = str(error)
                    status = 404 if "不存在" in message or "已不存在" in message else 400
                    self._json(status, {"error": message})
                except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的项目资料包请求"})
                return
            if parsed.path.startswith("/api/project-pack-references/"):
                parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
                if len(parts) != 4 or not parts[2].isdigit() or parts[3] != "refresh":
                    self._json(404, {"error": "找不到项目资料引用操作"})
                    return
                try:
                    self._body_json()
                    self._json(200, project_packs.refresh_reference(int(parts[2])))
                except ValueError as error:
                    self._json(404, {"error": str(error)})
                except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的刷新请求"})
                return
            if parsed.path in {"/api/bookmarks/preview", "/api/bookmarks/import"}:
                try:
                    payload = self._body_json()
                    html = payload.get("html")
                    preview = preview_bookmarks(parse_bookmark_html(html))
                    items = preview["items"]
                    if parsed.path.endswith("/preview"):
                        existing_by_url = store.bookmark_ids_by_url()
                        for item in items:
                            existing_id = (
                                existing_by_url.get(bookmark_url_key(item["url"]))
                                if item["valid"] else None
                            )
                            item["existing"] = existing_id is not None
                            item["existing_id"] = existing_id
                        self._json(200, preview)
                    else:
                        selected_indices = payload.get("selected_indices")
                        if selected_indices is None:
                            selected_indices = list(range(len(items)))
                        if not isinstance(selected_indices, list) or not all(
                            isinstance(index, int) and not isinstance(index, bool)
                            for index in selected_indices
                        ):
                            raise ValueError("所选书签编号必须是整数列表")
                        if len(set(selected_indices)) != len(selected_indices):
                            raise ValueError("所选书签编号不能重复")
                        if any(index < 0 or index >= len(items) for index in selected_indices):
                            raise ValueError("所选书签编号超出书签条目范围")
                        skip_existing = payload.get("skip_existing", False)
                        if not isinstance(skip_existing, bool):
                            raise ValueError("跳过已有链接选项必须是布尔值")
                        tags = payload.get("tags", [])
                        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                            raise ValueError("标签必须是字符串列表")

                        valid_records = [
                            items[index] for index in sorted(selected_indices) if items[index]["valid"]
                        ]
                        result = store.import_bookmarks(
                            valid_records, tags=tags, skip_existing=skip_existing
                        )
                        result["skipped"] = len(selected_indices) - len(valid_records)
                        self._json(200, result)
                except (ValueError, TypeError, OSError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的书签导入请求"})
                return
            if parsed.path == "/api/review-cards" or parsed.path.startswith("/api/review-cards/"):
                try:
                    payload = self._body_json()
                    if parsed.path == "/api/review-cards":
                        note_id = payload.get("note_id")
                        if not isinstance(note_id, int) or isinstance(note_id, bool):
                            raise ValueError("note_id 必须是整数")
                        card = review_cards.create(
                            note_id,
                            payload.get("excerpt"),
                            payload.get("question"),
                            payload.get("answer"),
                        )
                        self._json(201, {"card": card})
                        return

                    parts = parsed.path.strip("/").split("/")
                    if len(parts) not in {3, 4} or not parts[2].isdigit():
                        self._json(404, {"error": "找不到复习卡"})
                        return
                    card_id = int(parts[2])
                    if len(parts) == 4 and parts[3] == "answer":
                        remembered = payload.get("remembered")
                        if not isinstance(remembered, bool):
                            raise ValueError("remembered 必须是布尔值")
                        card = review_cards.answer(card_id, remembered)
                    elif len(parts) == 4 and parts[3] == "pause":
                        paused = payload.get("paused")
                        if not isinstance(paused, bool):
                            raise ValueError("paused 必须是布尔值")
                        card = review_cards.set_paused(card_id, paused)
                    elif len(parts) == 3:
                        card = review_cards.update(
                            card_id,
                            question=payload.get("question"),
                            answer=payload.get("answer"),
                            excerpt=payload.get("excerpt"),
                        )
                    else:
                        self._json(404, {"error": "找不到复习卡"})
                        return
                    self._json(200, {"card": card})
                except LookupError as error:
                    self._json(404, {"error": str(error)})
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的复习卡请求"})
                return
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
                        remarks = payload.get("remarks", "")
                        if not isinstance(name, str):
                            raise ValueError("name is required")
                        if display_name is not None and not isinstance(display_name, str):
                            raise ValueError("display_name must be a string")
                        if not isinstance(remarks, str):
                            raise ValueError("联系人备注必须是文本")
                        if not isinstance(aliases, list) or not all(
                            isinstance(alias, str) for alias in aliases
                        ):
                            raise ValueError("aliases must be a list of strings")
                        self._json(201, people_data.add(
                            name, display_name=display_name, aliases=aliases, remarks=remarks
                        ))
                        return

                    parts = parsed.path.strip("/").split("/")
                    if len(parts) == 3:
                        person_id = unquote(parts[2])
                        display_name = payload.get("display_name")
                        aliases = payload.get("aliases")
                        remarks = payload.get("remarks")
                        if display_name is not None and not isinstance(display_name, str):
                            raise ValueError("display_name must be a string")
                        if remarks is not None and not isinstance(remarks, str):
                            raise ValueError("联系人备注必须是文本")
                        if aliases is not None and (
                            not isinstance(aliases, list)
                            or not all(isinstance(alias, str) for alias in aliases)
                        ):
                            raise ValueError("aliases must be a list of strings")
                        person = people_data.update(
                            person_id,
                            display_name=display_name,
                            aliases=aliases,
                            remarks=remarks,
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
                            raise ValueError("沟通记录不能为空")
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
                    elif len(parts) == 4 and parts[3] == "topics":
                        content = payload.get("content")
                        if not isinstance(content, str):
                            raise ValueError("待聊话题不能为空")
                        person = people_data.add_topic(unquote(parts[2]), content)
                        if person is not None:
                            self._json(201, person)
                            return
                    elif len(parts) == 5 and parts[3] == "topics":
                        content = payload.get("content")
                        if not isinstance(content, str):
                            raise ValueError("待聊话题不能为空")
                        person = people_data.edit_topic(unquote(parts[2]), parts[4], content)
                    elif len(parts) == 6 and parts[3] == "topics" and parts[5] == "complete":
                        person = people_data.complete_topic(unquote(parts[2]), parts[4])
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

                    if parsed.path == "/api/inbox/batch-tag":
                        item_ids = payload.get("ids")
                        tags = payload.get("tags")
                        if not isinstance(item_ids, list) or not all(
                            isinstance(item_id, int) and not isinstance(item_id, bool)
                            for item_id in item_ids
                        ):
                            raise ValueError("ids must be a list of integers")
                        if not isinstance(tags, list) or not all(
                            isinstance(tag, str) for tag in tags
                        ):
                            raise ValueError("tags must be a list of strings")
                        self._json(200, inbox_store.batch_tag(item_ids, tags))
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
                    elif action == "discard":
                        deleted = inbox_store.discard(item_id)
                        self._json(
                            200 if deleted else 404,
                            {"deleted": True} if deleted else {"error": "Inbox item not found"},
                        )
                        return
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
                if len(parts) == 4 and parts[1] == "records" and parts[3] == "knowledge-links":
                    try:
                        payload = self._body_json()
                        related_id = payload.get("related_id")
                        description = payload.get("description", "")
                        if not isinstance(related_id, int) or isinstance(related_id, bool):
                            raise ValueError("related_id 必须是整数")
                        if not isinstance(description, str):
                            raise ValueError("关联说明必须是文本")
                        memory_id = unquote(parts[2])
                        missing_ids = [
                            identifier
                            for identifier in (memory_id, related_id)
                            if store.get(identifier) is None
                        ]
                        if missing_ids:
                            missing_id_text = "、".join(str(identifier) for identifier in missing_ids)
                            self._json(404, {"error": f"找不到记忆：{missing_id_text}"})
                            return
                        link = store.add_knowledge_link(
                            memory_id, related_id, description
                        )
                        if link is None:
                            missing_ids = [
                                identifier
                                for identifier in (memory_id, related_id)
                                if store.get(identifier) is None
                            ]
                            missing_id_text = "、".join(str(identifier) for identifier in missing_ids)
                            self._json(
                                404,
                                {"error": f"找不到记忆：{missing_id_text or memory_id}"},
                            )
                            return
                        self._json(
                            201,
                            link,
                        )
                    except ValueError as error:
                        status = 409 if str(error) == "这两条记忆已经关联" else 400
                        self._json(status, {"error": str(error) or "无效的关联请求"})
                    except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                        self._json(400, {"error": str(error) or "无效的关联请求"})
                    return
                if len(parts) == 4 and parts[1] == "records" and parts[3] == "bookmark-note":
                    try:
                        payload = self._body_json()
                        content = payload.get("note", payload.get("content"))
                        if not isinstance(content, str):
                            raise ValueError("个人备注必须是文本")
                        record = store.get(unquote(parts[2]))
                        if record is None:
                            self._json(404, {"error": "找不到记录"})
                        elif record.get("record_type") != "bookmark":
                            self._json(404, {"error": "找不到书签"})
                        else:
                            updated = store.save_bookmark_note(unquote(parts[2]), content)
                            self._json(200, updated)
                    except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                        self._json(400, {"error": str(error) or "无效的备注"})
                    return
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

        def do_PUT(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            digest_prefix = "/api/topic-digests/"
            if parsed.path.startswith(digest_prefix):
                digest_id = unquote(parsed.path.removeprefix(digest_prefix))
                try:
                    payload = self._body_json()
                    if payload.keys() - {"title", "body", "memory_ids"}:
                        raise ValueError("只支持编辑摘要标题、正文和引用记忆")
                    if not payload:
                        raise ValueError("请提供需要保存的主题摘要内容")
                    if "title" in payload and not isinstance(payload["title"], str):
                        raise ValueError("摘要标题必须是文本")
                    if "body" in payload and not isinstance(payload["body"], str):
                        raise ValueError("摘要正文必须是文本")
                    if "memory_ids" in payload and not isinstance(payload["memory_ids"], list):
                        raise ValueError("引用记忆编号必须是列表")
                    digest = topic_digests.update(
                        digest_id,
                        title=payload.get("title"),
                        body=payload.get("body"),
                        memory_ids=payload.get("memory_ids"),
                    )
                    self._json(
                        200 if digest is not None else 404,
                        digest if digest is not None else {"error": "找不到主题摘要"},
                    )
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的主题摘要请求"})
                return
            prefix = "/api/daily-review/today/"
            if not parsed.path.startswith(prefix):
                self._json(404, {"error": "Not found"})
                return
            note_id = parsed.path.removeprefix(prefix)
            if not note_id.isdigit() or int(note_id) < 1:
                self._json(404, {"error": "找不到记忆"})
                return
            try:
                payload = self._body_json()
                allowed = {"date", "section_key", "tags", "note", "reviewed"}
                if not payload or payload.keys() - allowed or not payload.keys() & {"tags", "note", "reviewed"}:
                    raise ValueError("请提供有效的标签、简短备注或回顾状态")
                if "date" in payload and not isinstance(payload["date"], str):
                    raise ValueError("回顾日期必须是文本")
                if "section_key" in payload and not isinstance(payload["section_key"], str):
                    raise ValueError("回顾分组必须是文本")
                if "tags" in payload and (
                    not isinstance(payload["tags"], list)
                    or not all(isinstance(tag, str) for tag in payload["tags"])
                ):
                    raise ValueError("标签必须是字符串列表")
                if "note" in payload and not isinstance(payload["note"], str):
                    raise ValueError("简短备注必须是文本")
                if "reviewed" in payload and not isinstance(payload["reviewed"], bool):
                    raise ValueError("回顾状态必须是布尔值")
                result = update_today_review(
                    store,
                    int(note_id),
                    day=payload.get("date"),
                    section_key=payload.get("section_key"),
                    tags=payload.get("tags"),
                    note=payload.get("note"),
                    reviewed=payload.get("reviewed"),
                )
                if result is None:
                    self._json(404, {"error": "找不到记忆"})
                    return
                self._json(200, result)
            except ValueError as error:
                message = str(error)
                self._json(404 if "找不到" in message or "不存在" in message else 400,
                           {"error": message})
            except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                self._json(400, {"error": str(error) or "无效的今日回顾请求"})

        def do_PATCH(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            expiry_parts = parsed.path.strip("/").split("/")
            if (
                len(expiry_parts) == 4
                and expiry_parts[:2] == ["api", "memories"]
                and expiry_parts[3] == "expiry"
            ):
                memory_id = unquote(expiry_parts[2])
                if not memory_id.isascii() or not memory_id.isdigit() or int(memory_id) < 1:
                    self._json(404, {"error": "找不到记忆"})
                    return
                try:
                    payload = self._body_json()
                    if payload.keys() != {"expires_on"}:
                        raise ValueError("请求只接受 expires_on 字段")
                    expires_on = payload["expires_on"]
                    if expires_on is not None:
                        if not isinstance(expires_on, str):
                            raise ValueError("到期日期必须是 YYYY-MM-DD 日期或 null")
                        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires_on) is None:
                            raise ValueError("到期日期必须使用 YYYY-MM-DD 格式")
                        try:
                            expires_on = date.fromisoformat(expires_on).isoformat()
                        except ValueError as error:
                            raise ValueError("到期日期无效") from error
                    memory = store.set_expiry(memory_id, expires_on)
                    self._json(
                        200 if memory is not None else 404,
                        memory if memory is not None else {"error": "找不到记忆"},
                    )
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的记忆到期日期请求"})
                return
            collection_prefix = "/api/smart-collections/"
            if parsed.path.startswith(collection_prefix):
                collection_id = parsed.path.removeprefix(collection_prefix)
                if not collection_id.isdigit():
                    self._json(404, {"error": "找不到智能集合"})
                    return
                try:
                    payload = self._body_json()
                    if payload.keys() - {"name", "filters"}:
                        raise ValueError("只支持更新集合名称和筛选条件")
                    collection = smart_collections.update(
                        int(collection_id),
                        name=payload.get("name"),
                        filters=payload.get("filters"),
                    )
                    self._json(
                        200 if collection is not None else 404,
                        collection if collection is not None else {"error": "找不到智能集合"},
                    )
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的智能集合请求"})
                return
            if parsed.path.startswith("/api/records/"):
                parts = parsed.path.strip("/").split("/")
                if len(parts) == 5 and parts[1] == "records" and parts[3] == "knowledge-links":
                    try:
                        payload = self._body_json()
                        description = payload.get("description")
                        if not isinstance(description, str):
                            raise ValueError("关联说明必须是文本")
                        link = store.update_knowledge_link(
                            unquote(parts[2]), unquote(parts[4]), description
                        )
                        self._json(
                            200 if link is not None else 404,
                            link if link is not None else {"error": "找不到关联"},
                        )
                    except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                        self._json(400, {"error": str(error) or "无效的关联请求"})
                    return
            if parsed.path.startswith("/api/reading-queue/"):
                memory_id = unquote(parsed.path.removeprefix("/api/reading-queue/"))
                if not memory_id.isdigit() or int(memory_id) < 1:
                    self._json(404, {"error": "待读清单记录不存在"})
                    return
                try:
                    payload = self._body_json()
                    allowed = {"status", "progress", "review"}
                    if not payload or payload.keys() - allowed:
                        raise ValueError("请提供有效的阅读状态、进度或短评")
                    if "status" in payload and not isinstance(payload["status"], str):
                        raise ValueError("阅读状态必须是文本")
                    if "progress" in payload and (
                        not isinstance(payload["progress"], int)
                        or isinstance(payload["progress"], bool)
                    ):
                        raise ValueError("阅读进度必须是整数")
                    if "review" in payload and not isinstance(payload["review"], str):
                        raise ValueError("短评必须是文本")
                    item = reading_queue.update(
                        memory_id,
                        status=payload.get("status"),
                        progress=payload.get("progress"),
                        review=payload.get("review"),
                    )
                    self._json(200, item)
                except ValueError as error:
                    message = str(error)
                    status = 404 if "找不到编号" in message or "尚未加入" in message else 400
                    self._json(status, {"error": message})
                except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的阅读进度请求"})
                return
            if parsed.path.startswith("/api/project-packs/"):
                parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
                if len(parts) != 3 or not parts[2].isdigit():
                    self._json(404, {"error": "找不到项目资料包"})
                    return
                try:
                    payload = self._body_json()
                    allowed = {"name", "description", "background", "decisions", "next_steps"}
                    if payload.keys() - allowed:
                        raise ValueError("项目资料包字段无效")
                    if not all(isinstance(value, str) for value in payload.values()):
                        raise ValueError("项目资料包内容必须是文本")
                    self._json(200, project_packs.save(int(parts[2]), **payload))
                except ValueError as error:
                    message = str(error)
                    status = 404 if "不存在" in message else 400
                    self._json(status, {"error": message})
                except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的项目资料包请求"})
                return
            if parsed.path.startswith("/api/project-pack-references/"):
                parts = [unquote(part) for part in parsed.path.strip("/").split("/")]
                if len(parts) != 3 or not parts[2].isdigit():
                    self._json(404, {"error": "找不到项目资料引用"})
                    return
                try:
                    payload = self._body_json()
                    note = payload.get("note")
                    if not isinstance(note, str) or payload.keys() != {"note"}:
                        raise ValueError("用户备注必须是文本")
                    self._json(200, project_packs.update_reference(int(parts[2]), note=note))
                except ValueError as error:
                    message = str(error)
                    status = 404 if "不存在" in message else 400
                    self._json(status, {"error": message})
                except (TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无效的项目资料引用请求"})
                return
            self._json(404, {"error": "Not found"})

        def do_DELETE(self) -> None:  # noqa: N802
            parsed = urlparse(self.path)
            parts = parsed.path.strip("/").split("/")
            if len(parts) == 4 and parts[:2] == ["api", "records"] and parts[3] == "tags":
                try:
                    payload = self._body_json()
                    tags = payload.get("tags")
                    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
                        raise ValueError("标签必须是文本列表")
                    memory = store.remove_tags(unquote(parts[2]), tags)
                    self._json(
                        200 if memory is not None else 404,
                        memory if memory is not None else {"error": "找不到记忆"},
                    )
                except (ValueError, TypeError, sqlite3.Error, json.JSONDecodeError) as error:
                    self._json(400, {"error": str(error) or "无法移除记忆标签"})
                return
            if len(parts) == 4 and parts[:2] == ["api", "records"] and parts[3] == "pin":
                memory = store.unpin_memory(unquote(parts[2]))
                self._json(200 if memory is not None else 404,
                           memory if memory is not None else {"error": "找不到记忆"})
                return
            collection_prefix = "/api/smart-collections/"
            collection_id = parsed.path.removeprefix(collection_prefix)
            if parsed.path.startswith(collection_prefix) and collection_id.isdigit():
                deleted = smart_collections.delete(int(collection_id))
                self._json(
                    200 if deleted else 404,
                    {"deleted": True} if deleted else {"error": "找不到智能集合"},
                )
                return
            if parsed.path.startswith("/api/records/"):
                parts = parsed.path.strip("/").split("/")
                if len(parts) == 5 and parts[1] == "records" and parts[3] == "related-memories":
                    source_id, related_id = unquote(parts[2]), unquote(parts[4])
                    if store.get(source_id) is None or store.get(related_id) is None:
                        self._json(404, {"error": "找不到记忆"})
                    elif source_id == related_id:
                        self._json(400, {"error": "不能隐藏当前记忆"})
                    else:
                        try:
                            related_memories.hide(source_id, related_id)
                            self._json(200, {"hidden": True})
                        except (ValueError, TypeError, sqlite3.Error) as error:
                            self._json(400, {"error": str(error) or "无法隐藏这条推荐"})
                    return
                if len(parts) == 5 and parts[1] == "records" and parts[3] == "knowledge-links":
                    try:
                        deleted = store.remove_knowledge_link(
                            unquote(parts[2]), unquote(parts[4])
                        )
                        self._json(
                            200 if deleted else 404,
                            {"deleted": True} if deleted else {"error": "找不到关联"},
                        )
                    except (ValueError, TypeError, sqlite3.Error) as error:
                        self._json(400, {"error": str(error) or "无效的关联请求"})
                    return
            reference_prefix = "/api/project-pack-references/"
            reference_id = parsed.path.removeprefix(reference_prefix)
            if parsed.path.startswith(reference_prefix) and reference_id.isdigit():
                deleted = project_packs.remove_reference(int(reference_id))
                self._json(
                    200 if deleted else 404,
                    {"deleted": deleted} if deleted else {"error": "找不到项目资料引用"},
                )
                return
            prefix = "/api/review-cards/"
            card_id = parsed.path.removeprefix(prefix)
            if parsed.path.startswith(prefix) and card_id.isdigit():
                deleted = review_cards.delete(int(card_id))
                self._json(200 if deleted else 404,
                           {"deleted": deleted} if deleted else {"error": "找不到复习卡"})
                return
            self._json(404, {"error": "Not found"})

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
    print(f"个人记忆库搜索页面：http://{host}:{server.server_port}")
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
