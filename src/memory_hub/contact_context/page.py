"""Browser interface for contact context."""

_CONTACTS_PAGE = r'''<!doctype html>
<html lang="zh-CN">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>联系人 · 个人记忆库</title>
<style>
body { font: 16px system-ui, sans-serif; color: #20252d; background: #f4f6f8; max-width: 920px; margin: 2rem auto; padding: 0 1rem; }
form, article, .panel { background: white; border: 1px solid #dce1e6; border-radius: 9px; padding: 1rem; margin: 1rem 0; }
label { display: block; margin: .6rem 0; }
input, textarea { display: block; width: 100%; box-sizing: border-box; padding: .55rem; border: 1px solid #b9c2cc; border-radius: 5px; margin-top: .2rem; font: inherit; }
textarea { min-height: 4rem; }
button { padding: .5rem .7rem; margin: .2rem; background: #145fc0; color: white; border: 0; border-radius: 5px; cursor: pointer; }
button:disabled { opacity: .6; cursor: default; }
.secondary { background: #526171; }
.muted { color: #65717e; font-size: .9rem; }
.pill { display: inline-block; background: #edf2f7; padding: .2rem .5rem; border-radius: 1rem; font-size: .82rem; margin: .15rem; }
.row { display: flex; align-items: start; justify-content: space-between; gap: 1rem; }
.actions { display: flex; flex-wrap: wrap; gap: .4rem; margin: .7rem 0; }
a { color: #145fc0; }
pre { white-space: pre-wrap; font: inherit; }
</style>
<body>
<h1><a href="/contacts">联系人</a></h1>
<p><a href="/">搜索记忆</a> · <a href="/people">人物</a> · <a href="/timeline">时间线</a> · <a href="/inbox">收件箱</a></p>
<div id="status" class="muted" aria-live="polite"></div>
<main id="app"></main>
<script>
const app = document.querySelector('#app');
const status = document.querySelector('#status');
const contactPath = location.pathname.match(/^\/contacts\/(\d+)$/);
const pendingMemoryId = new URLSearchParams(location.search).get('memory_id');

async function request(path, data, method) {
  const response = await fetch(path, {
    method: method || (data ? 'POST' : 'GET'),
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

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function showContact(contact) {
  history.pushState({}, '', `/contacts/${contact.id}`);
  loadContact(contact.id);
}

async function loadList(query = '') {
  app.replaceChildren();
  const find = document.createElement('form');
  find.innerHTML = '<label>按姓名或别名查找联系人<input name="query"></label><button>查找</button>';
  find.elements.query.value = query;
  find.addEventListener('submit', event => {
    event.preventDefault();
    loadList(find.elements.query.value.trim());
  });
  app.append(find);

  const create = document.createElement('form');
  create.innerHTML = '<h2>新建联系人</h2><label>姓名<input name="name" required></label>' +
    '<label>别名，使用逗号分隔<input name="aliases" placeholder="昵称或其他称呼"></label>' +
    '<label>备注<textarea name="notes" placeholder="手动记录的沟通背景"></textarea></label>' +
    '<button>保存联系人</button>';
  create.addEventListener('submit', async event => {
    event.preventDefault();
    try {
      const data = new FormData(create);
      const contact = await request('/api/contacts', {
        name: String(data.get('name') || '').trim(),
        aliases: aliasesFrom(String(data.get('aliases') || '')),
        notes: String(data.get('notes') || '').trim(),
      });
      showContact(contact);
    } catch (error) { status.textContent = error.message; }
  });
  app.append(create);

  try {
    const contacts = await request('/api/contacts' + (query ? '?' + new URLSearchParams({ q: query }) : ''));
    const heading = element('h2', query ? `“${query}”的搜索结果` : '联系人');
    app.append(heading);
    if (!contacts.length) app.append(element('p', '还没有联系人。', 'muted'));
    for (const contact of contacts) {
      const item = document.createElement('article');
      const name = document.createElement('a');
      name.href = `/contacts/${contact.id}`;
      name.textContent = contact.name;
      const meta = element('p', contact.aliases.length ? `别名：${contact.aliases.join('、')}` : '', 'muted');
      const notes = element('p', contact.notes || '', 'muted');
      item.append(name, meta, notes);
      if (pendingMemoryId && /^\d+$/.test(pendingMemoryId)) {
        const link = document.createElement('button');
        link.type = 'button';
        link.textContent = `关联记忆 #${pendingMemoryId}`;
        link.addEventListener('click', async () => {
          try {
            const updated = await request(`/api/contacts/${contact.id}/memories`, { memory_id: Number(pendingMemoryId) });
            showContact(updated);
          } catch (error) { status.textContent = error.message; }
        });
        item.append(link);
      }
      app.append(item);
    }
    status.textContent = `${contacts.length} 位联系人`;
  } catch (error) { status.textContent = error.message; }
}

async function loadContact(identifier) {
  app.replaceChildren();
  try {
    const contact = await request(`/api/contacts/${encodeURIComponent(identifier)}`);
    status.textContent = '';
    const title = element('h2', contact.name);
    app.append(title);
    if (contact.aliases.length) app.append(element('p', `别名：${contact.aliases.join('、')}`, 'muted'));
    if (contact.notes) {
      const notes = element('pre', contact.notes);
      app.append(element('h3', '备注'), notes);
    }

    const editDetails = document.createElement('details');
    const editSummary = element('summary', '编辑联系人信息');
    const edit = document.createElement('form');
    edit.innerHTML = '<label>姓名<input name="name" required></label>' +
      '<label>别名，使用逗号分隔<input name="aliases"></label>' +
      '<label>备注<textarea name="notes"></textarea></label><button>保存修改</button>';
    edit.elements.name.value = contact.name;
    edit.elements.aliases.value = contact.aliases.join(', ');
    edit.elements.notes.value = contact.notes || '';
    edit.addEventListener('submit', async event => {
      event.preventDefault();
      try {
        await request(`/api/contacts/${contact.id}`, {
          name: edit.elements.name.value.trim(),
          aliases: aliasesFrom(edit.elements.aliases.value),
          notes: edit.elements.notes.value.trim(),
        });
        await loadContact(contact.id);
      } catch (error) { status.textContent = error.message; }
    });
    editDetails.append(editSummary, edit);
    app.append(editDetails);

    const memories = document.createElement('section');
    memories.append(element('h2', '沟通记忆'));
    const search = document.createElement('form');
    search.innerHTML = '<label>搜索已有记忆<input name="query" required placeholder="输入主题、短语或关键词"></label><button>查找记忆</button>';
    const found = document.createElement('div');
    search.addEventListener('submit', async event => {
      event.preventDefault();
      try {
        const query = search.elements.query.value.trim();
        const result = await request('/api/search?' + new URLSearchParams({ q: query, limit: '30' }));
        found.replaceChildren();
        const linkedIds = new Set(contact.memories.map(memory => Number(memory.id)));
        for (const memory of result.results || []) {
          const card = document.createElement('article');
          card.className = 'row';
          const details = document.createElement('div');
          details.append(element('h3', memory.title || `记忆 #${memory.id}`));
          details.append(element('p', memory.snippet || '', 'muted'));
          const source = document.createElement('a');
          source.href = `/records/${memory.id}`;
          source.textContent = '打开原记忆';
          details.append(source);
          const add = document.createElement('button');
          add.type = 'button';
          add.disabled = linkedIds.has(Number(memory.id));
          add.textContent = add.disabled ? '已关联' : '关联到此联系人';
          add.addEventListener('click', async () => {
            try {
              await request(`/api/contacts/${contact.id}/memories`, { memory_id: Number(memory.id) });
              await loadContact(contact.id);
            } catch (error) { status.textContent = error.message; }
          });
          card.append(details, add);
          found.append(card);
        }
        if (!found.childElementCount) found.append(element('p', '没有找到记忆。', 'muted'));
      } catch (error) { status.textContent = error.message; }
    });
    memories.append(search, found);
    if (!contact.memories.length) memories.append(element('p', '还没有关联记忆。', 'muted'));
    for (const memory of contact.memories) {
      const card = document.createElement('article');
      card.append(element('div', memory.created_at, 'muted'));
      card.append(element('h3', memory.title || `记忆 #${memory.id}`));
      card.append(element('pre', memory.content));
      const source = document.createElement('a');
      source.href = memory.source_ref?.href || `/records/${memory.id}`;
      source.textContent = '打开原记忆详情';
      const unlink = document.createElement('button');
      unlink.type = 'button';
      unlink.className = 'secondary';
      unlink.textContent = '取消关联';
      unlink.addEventListener('click', async () => {
        try {
          await request(`/api/contacts/${contact.id}/memories/${memory.id}`, undefined, 'DELETE');
          await loadContact(contact.id);
        } catch (error) { status.textContent = error.message; }
      });
      card.append(source, unlink);
      memories.append(card);
    }
    app.append(memories);

    const topics = document.createElement('section');
    topics.append(element('h2', '待聊话题'));
    const topicForm = document.createElement('form');
    topicForm.innerHTML = '<label>记录一个下次想聊的话题<textarea name="text" required></textarea></label><button>添加话题</button>';
    topicForm.addEventListener('submit', async event => {
      event.preventDefault();
      try {
        await request(`/api/contacts/${contact.id}/topics`, { text: topicForm.elements.text.value.trim() });
        await loadContact(contact.id);
      } catch (error) { status.textContent = error.message; }
    });
    topics.append(topicForm);
    if (!contact.topics.length) topics.append(element('p', '还没有记录待聊话题。', 'muted'));
    for (const topic of contact.topics) {
      const card = document.createElement('article');
      const text = document.createElement('textarea');
      text.value = topic.text;
      const save = document.createElement('button');
      save.type = 'button';
      save.textContent = '保存话题';
      save.addEventListener('click', async () => {
        try {
          await request(`/api/contacts/${contact.id}/topics/${topic.id}`, { text: text.value.trim() });
          await loadContact(contact.id);
        } catch (error) { status.textContent = error.message; }
      });
      const toggle = document.createElement('button');
      toggle.type = 'button';
      toggle.className = 'secondary';
      toggle.textContent = topic.done ? '恢复为待聊' : '标记已聊';
      toggle.addEventListener('click', async () => {
        try {
          await request(`/api/contacts/${contact.id}/topics/${topic.id}`, { done: !topic.done });
          await loadContact(contact.id);
        } catch (error) { status.textContent = error.message; }
      });
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'secondary';
      remove.textContent = '删除';
      remove.addEventListener('click', async () => {
        try {
          await request(`/api/contacts/${contact.id}/topics/${topic.id}`, undefined, 'DELETE');
          await loadContact(contact.id);
        } catch (error) { status.textContent = error.message; }
      });
      card.append(element('div', topic.done ? '已聊' : '待聊', 'pill'), text, save, toggle, remove);
      topics.append(card);
    }
    app.append(topics);

    const brief = document.createElement('section');
    brief.append(element('h2', '交流前回顾单'));
    const briefText = document.createElement('pre');
    const briefActions = document.createElement('div');
    briefActions.className = 'actions';
    const refreshBrief = document.createElement('button');
    refreshBrief.type = 'button';
    refreshBrief.textContent = '生成回顾单';
    const copyBrief = document.createElement('button');
    copyBrief.type = 'button';
    copyBrief.className = 'secondary';
    copyBrief.textContent = '复制回顾单';
    const briefStatus = element('p', '', 'muted');
    async function loadBrief() {
      const value = await request(`/api/contacts/${contact.id}/brief`);
      briefText.textContent = value.markdown;
      return value.markdown;
    }
    async function copyText(value) {
      try {
        await navigator.clipboard.writeText(value);
        return;
      } catch (_) {
        const field = document.createElement('textarea');
        field.value = value;
        field.setAttribute('readonly', '');
        field.style.position = 'fixed';
        field.style.opacity = '0';
        document.body.append(field);
        field.select();
        const copied = document.execCommand('copy');
        field.remove();
        if (!copied) throw Error('浏览器不支持自动复制');
      }
    }
    refreshBrief.addEventListener('click', async () => {
      try { await loadBrief(); briefStatus.textContent = '回顾单已更新。'; }
      catch (error) { briefStatus.textContent = error.message; }
    });
    copyBrief.addEventListener('click', async () => {
      try {
        const value = briefText.textContent || await loadBrief();
        await copyText(value);
        briefStatus.textContent = '回顾单已复制。';
      } catch (error) { briefStatus.textContent = `无法复制回顾单：${error.message}`; }
    });
    briefActions.append(refreshBrief, copyBrief);
    brief.append(briefActions, briefText, briefStatus);
    app.append(brief);
    await loadBrief();

    const back = document.createElement('a');
    back.href = '/contacts';
    back.textContent = '← 返回联系人列表';
    app.append(back);
  } catch (error) { status.textContent = error.message; }
}

if (contactPath) loadContact(contactPath[1]);
else loadList();

window.addEventListener('popstate', () => {
  const current = location.pathname.match(/^\/contacts\/(\d+)$/);
  if (current) loadContact(current[1]);
  else loadList();
});
</script>
</body>
</html>'''
