#!/usr/bin/env node

import { mkdtemp, readdir, rm, access } from 'node:fs/promises';
import { constants } from 'node:fs';
import { spawn } from 'node:child_process';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const args = process.argv.slice(2);
const flags = new Map();
const positional = [];
for (let i = 0; i < args.length; i += 1) {
  if (args[i].startsWith('--')) {
    const [key, inline] = args[i].slice(2).split('=', 2);
    const value = inline ?? (args[i + 1]?.startsWith('--') ? '' : args[++i] ?? '');
    flags.set(key, value);
  } else {
    positional.push(args[i]);
  }
}

const base = new URL(positional[0] || 'http://127.0.0.1:8000');
const explicitChrome = flags.get('chrome') || positional[1] || process.env.CHROME_PATH;
const requestedPerson = flags.get('person') || '';
const requestedTag = flags.get('tag') || '';

function fail(message) {
  throw new Error(message);
}

async function findChrome() {
  if (explicitChrome) {
    try {
      await access(explicitChrome, constants.X_OK);
      return path.resolve(explicitChrome);
    } catch {
      fail(`Chrome 不可执行：${explicitChrome}`);
    }
  }
  const fixed = [
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/google-chrome',
    '/root/.cache/ms-playwright/chromium_headless_shell-1255/chrome-headless-shell-linux64/chrome-headless-shell',
    '/root/.cache/ms-playwright/chromium_headless_shell-1194/chrome-linux/headless_shell',
    '/root/.cache/ms-playwright/chromium-1255/chrome-linux64/chrome',
    '/root/.cache/ms-playwright/chromium-1194/chrome-linux/chrome',
  ];
  for (const candidate of fixed) {
    try {
      await access(candidate, constants.X_OK);
      return candidate;
    } catch { /* Try the next common installation path. */ }
  }
  for (const parent of ['/root/.cache/ms-playwright', path.join(os.homedir(), '.cache/ms-playwright')]) {
    try {
      const versions = await readdir(parent);
      for (const version of versions.filter(name => name.startsWith('chromium_headless_shell-')).reverse()) {
        for (const relative of [
          'chrome-headless-shell-linux64/chrome-headless-shell',
          'chrome-linux/headless_shell',
        ]) {
          const candidate = path.join(parent, version, relative);
          try {
            await access(candidate, constants.X_OK);
            return candidate;
          } catch { /* Keep looking. */ }
        }
      }
    } catch { /* Cache directory is optional. */ }
  }
  fail('找不到 Chrome；请传入可执行文件路径，或设置 CHROME_PATH。');
}

function peopleOf(record) {
  if (Array.isArray(record.people)) return record.people.map(String).map(value => value.trim()).filter(Boolean);
  if (typeof record.people === 'string') return record.people.split(',').map(value => value.trim()).filter(Boolean);
  return [];
}

function tagsOf(record) {
  return Array.isArray(record.tags) ? record.tags.map(String) : [];
}

async function getTimeline() {
  const response = await fetch(new URL('/api/timeline?basis=occurrence', base));
  if (!response.ok) fail(`读取时间线 API 失败：HTTP ${response.status}`);
  const payload = await response.json();
  if (!Array.isArray(payload.groups)) fail('时间线 API 没有返回日期分组。');
  return payload.groups.flatMap(group => (group.results || []).map(record => ({
    ...record,
    timelineDate: record.effective_date || group.date,
  })));
}

function findTestData(records) {
  const target = records.find(record =>
    (!requestedPerson || peopleOf(record).includes(requestedPerson)) &&
    (!requestedTag || tagsOf(record).includes(requestedTag)) &&
    peopleOf(record).length > 0 && tagsOf(record).length > 0,
  );
  if (!target) {
    const requested = [requestedPerson && `人物“${requestedPerson}”`, requestedTag && `标签“${requestedTag}”`]
      .filter(Boolean).join('、');
    fail(`没有找到同时关联人物和标签的示例记忆${requested ? `（${requested}）` : ''}；请先准备跨月且带人物、标签的记录。`);
  }
  const person = requestedPerson || peopleOf(target)[0];
  const tag = requestedTag || tagsOf(target)[0];
  const targetDate = String(target.timelineDate || '');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(targetDate)) fail('示例记忆没有有效的时间线日期。');
  const targetMonth = targetDate.slice(0, 7);
  const alternate = records.find(record => String(record.timelineDate || '').slice(0, 7) !== targetMonth);
  if (!alternate) fail('时间线至少需要横跨两个不同月份的记忆，才能验证月份跳转。');
  return {
    target,
    person,
    tag,
    targetDate,
    targetMonth,
    alternateMonth: String(alternate.timelineDate).slice(0, 7),
    alternateId: Number(alternate.id),
  };
}

async function freePort() {
  const server = net.createServer();
  await new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  const { port } = server.address();
  await new Promise(resolve => server.close(resolve));
  return port;
}

async function pollJson(url, predicate, message) {
  const deadline = Date.now() + 12000;
  let lastError;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url);
      if (response.ok) {
        const value = await response.json();
        if (predicate(value)) return value;
      }
    } catch (error) {
      lastError = error;
    }
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  fail(`${message}${lastError ? `：${lastError.message}` : ''}`);
}

class Cdp {
  constructor(url) {
    this.socket = new WebSocket(url);
    this.nextId = 0;
    this.pending = new Map();
    this.ready = new Promise((resolve, reject) => {
      this.socket.addEventListener('open', resolve, { once: true });
      this.socket.addEventListener('error', reject, { once: true });
    });
    this.socket.addEventListener('message', event => {
      const message = JSON.parse(event.data);
      if (!message.id) return;
      const pending = this.pending.get(message.id);
      if (!pending) return;
      this.pending.delete(message.id);
      if (message.error) pending.reject(new Error(`${pending.method}: ${message.error.message}`));
      else pending.resolve(message.result);
    });
  }

  async send(method, params = {}) {
    await this.ready;
    const id = ++this.nextId;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { method, resolve, reject });
      this.socket.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        const pending = this.pending.get(id);
        if (pending) {
          this.pending.delete(id);
          reject(new Error(`Chrome CDP 超时：${method}`));
        }
      }, 10000).unref?.();
    });
  }

  async evaluate(expression) {
    const response = await this.send('Runtime.evaluate', {
      expression,
      awaitPromise: true,
      returnByValue: true,
      userGesture: true,
    });
    if (response.exceptionDetails) {
      fail(response.exceptionDetails.exception?.description || response.exceptionDetails.text);
    }
    return response.result?.value;
  }

  close() {
    if (this.socket.readyState === WebSocket.OPEN) this.socket.close();
  }
}

async function waitUntil(cdp, expression, description, timeout = 10000) {
  const deadline = Date.now() + timeout;
  while (Date.now() < deadline) {
    if (await cdp.evaluate(expression)) return;
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  fail(`等待超时：${description}`);
}

async function clickAndWaitForPathname(cdp, clickExpression, pathname, description) {
  try {
    await cdp.evaluate(clickExpression);
  } catch (error) {
    if (!/Inspected target navigated or closed/.test(error.message)) throw error;
  }
  await waitUntil(cdp, `location.pathname === ${JSON.stringify(pathname)}`, description);
}

function hasRecordExpression(id) {
  return `Array.from(document.querySelectorAll('#timeline-results a[href]')).some(a => /\\/records\\/${id}(?:$|[?#])/.test(a.getAttribute('href') || ''))`;
}

async function setValueAndDispatch(cdp, selector, value) {
  const expression = `(() => {
    const field = document.querySelector(${JSON.stringify(selector)});
    if (!field) throw new Error('找不到控件：' + ${JSON.stringify(selector)});
    field.value = ${JSON.stringify(value)};
    field.dispatchEvent(new Event('input', { bubbles: true }));
    field.dispatchEvent(new Event('change', { bubbles: true }));
    return field.value;
  })()`;
  return cdp.evaluate(expression);
}

async function jump(cdp, fieldSelector, value, buttonSelector, expectedId, label) {
  await setValueAndDispatch(cdp, fieldSelector, value);
  await cdp.evaluate(`(() => {
    const button = document.querySelector(${JSON.stringify(buttonSelector)});
    if (!button) throw new Error('找不到跳转按钮：' + ${JSON.stringify(buttonSelector)});
    button.click();
  })()`);
  await waitUntil(cdp, hasRecordExpression(expectedId), `${label}后显示对应记忆`);
}

async function setPersonAndTag(cdp, person, tag) {
  const actualPerson = await cdp.evaluate(`(() => {
    const field = document.querySelector('#timeline-filters [name="person"]');
    if (!field) throw new Error('时间线没有人物筛选控件');
    if (field.tagName === 'SELECT') {
      const option = Array.from(field.options).find(item => item.value === ${JSON.stringify(person)} || item.textContent.trim() === ${JSON.stringify(person)});
      if (!option) throw new Error('人物筛选中没有“' + ${JSON.stringify(person)} + '”');
      field.value = option.value;
    } else {
      field.value = ${JSON.stringify(person)};
    }
    field.dispatchEvent(new Event('input', { bubbles: true }));
    field.dispatchEvent(new Event('change', { bubbles: true }));
    const tagField = document.querySelector('#timeline-filters [name="tag"]');
    if (!tagField) throw new Error('时间线没有标签筛选控件');
    tagField.value = ${JSON.stringify(tag)};
    tagField.dispatchEvent(new Event('input', { bubbles: true }));
    tagField.dispatchEvent(new Event('change', { bubbles: true }));
    const basis = document.querySelector('#timeline-filters [name="basis"]');
    if (basis) basis.value = 'occurrence';
    document.querySelector('#timeline-filters').requestSubmit();
    return field.value;
  })()`);
  return actualPerson;
}

async function assertPageMatchesTimelineApi(cdp) {
  const result = await cdp.evaluate(`(async () => {
    const form = document.querySelector('#timeline-filters');
    const parameters = new URLSearchParams(new FormData(form));
    const response = await fetch('/api/timeline?' + parameters.toString());
    if (!response.ok) throw new Error('筛选时间线 API 返回 HTTP ' + response.status);
    const timeline = await response.json();
    const apiIds = timeline.groups.flatMap(group => (group.results || []).map(record => Number(record.id))).sort((a, b) => a - b);
    const pageIds = Array.from(document.querySelectorAll('#timeline-results a[href]'))
      .map(link => Number((link.getAttribute('href') || '').match(/\\/records\\/(\\d+)/)?.[1]))
      .filter(Number.isFinite)
      .sort((a, b) => a - b);
    return { apiIds, pageIds };
  })()`);
  if (JSON.stringify(result.apiIds) !== JSON.stringify(result.pageIds)) {
    fail(`网页筛选结果与 API 不一致：${JSON.stringify(result)}`);
  }
}

async function assertEntryShowsMemoryDetails(cdp, target, person, tag) {
  const articleText = await cdp.evaluate(`(() => {
    const link = Array.from(document.querySelectorAll('#timeline-results a[href]'))
      .find(item => /\\/records\\/${Number(target.id)}(?:$|[?#])/.test(item.getAttribute('href') || ''));
    return link?.closest('article')?.innerText || '';
  })()`);
  const summary = String(target.snippet || target.content || '').trim().slice(0, 24);
  const expectedFields = [
    [String(target.title || `记忆 #${target.id}`), '标题'],
    [person, '关联人物'],
    [tag, '标签'],
    [summary, '摘要'],
  ];
  for (const [value, label] of expectedFields) {
    if (!value || !articleText.includes(value)) {
      fail(`时间线记忆卡片没有显示${label}“${value}”：${articleText}`);
    }
  }
}

async function runBrowser(chromePath, targetData) {
  const profile = await mkdtemp(path.join(ROOT, '.timeline-browser-smoke-'));
  const port = await freePort();
  let browser;
  let cdp;
  try {
    browser = spawn(chromePath, [
      '--headless', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
      '--disable-breakpad', '--no-first-run', '--no-default-browser-check',
      '--remote-allow-origins=*', `--remote-debugging-port=${port}`,
      '--remote-debugging-address=127.0.0.1', `--user-data-dir=${profile}`, 'about:blank',
    ], { stdio: 'ignore' });
    browser.once('error', error => fail(`无法启动 Chrome：${error.message}`));
    const endpoint = `http://127.0.0.1:${port}`;
    await pollJson(`${endpoint}/json/version`, value => Boolean(value.webSocketDebuggerUrl), 'Chrome 未能启动');
    const pages = await pollJson(`${endpoint}/json/list`, value => Array.isArray(value) && value.some(item => item.type === 'page'), 'Chrome 没有可用页面');
    const page = pages.find(item => item.type === 'page');
    cdp = new Cdp(page.webSocketDebuggerUrl);
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 320, deviceScaleFactor: 1, mobile: false });
    await cdp.send('Page.navigate', { url: new URL('/timeline', base).href });
    await waitUntil(cdp, `document.readyState === 'complete' && Boolean(document.querySelector('#timeline-filters'))`, '时间线页面加载');
    await waitUntil(cdp, `!document.querySelector('#timeline-status')?.textContent.includes('正在加载')`, '初始时间线加载');

    const { target, person, tag, targetDate, targetMonth, alternateMonth, alternateId } = targetData;
    await jump(cdp, '#timeline-month', alternateMonth, '#jump-month', alternateId, '跳转到其他月份');
    await jump(cdp, '#timeline-month', targetMonth, '#jump-month', Number(target.id), '跳转到目标月份');
    const selectedPerson = await setPersonAndTag(cdp, person, tag);
    await waitUntil(cdp, hasRecordExpression(Number(target.id)), '人物和标签筛选后保留目标记忆');
    await assertPageMatchesTimelineApi(cdp);
    await assertEntryShowsMemoryDetails(cdp, target, person, tag);
    await jump(cdp, '#timeline-day', targetDate, '#jump-day', Number(target.id), '跳转到目标日期');

    const unsubmittedQuery = '__未提交筛选__';
    await setValueAndDispatch(cdp, '#timeline-filters [name="q"]', unsubmittedQuery);
    const targetTitle = String(target.title || `记忆 #${target.id}`);
    const position = await cdp.evaluate(`(() => {
      const link = Array.from(document.querySelectorAll('#timeline-results a[href]')).find(a => /\\/records\\/${Number(target.id)}(?:$|[?#])/.test(a.getAttribute('href') || ''));
      if (!link) throw new Error('筛选结果中找不到目标记忆详情链接');
      link.closest('article')?.scrollIntoView({ block: 'center' });
      return window.scrollY;
    })()`);
    if (Number(position) <= 0) fail('浏览器冒烟数据未产生非零滚动位置，无法验证详情返回时的滚动恢复。');
    await clickAndWaitForPathname(cdp, `(() => {
      const link = Array.from(document.querySelectorAll('#timeline-results a[href]')).find(a => /\\/records\\/${Number(target.id)}(?:$|[?#])/.test(a.getAttribute('href') || ''));
      if (!link) throw new Error('找不到目标记忆详情链接');
      link.click();
    })()`, `/records/${Number(target.id)}`, '打开记忆详情');
    try {
      await waitUntil(cdp, `Array.from(document.querySelectorAll('h2')).some(node => node.textContent.trim() === ${JSON.stringify(targetTitle)})`, '详情标题显示');
    } catch (error) {
      const detailState = await cdp.evaluate(`({ title: document.title, headings: Array.from(document.querySelectorAll('h1,h2')).map(node => node.textContent.trim()), status: document.querySelector('#status')?.textContent, body: document.body.innerText.slice(0, 600) })`);
      fail(`${error.message}；详情页状态：${JSON.stringify(detailState)}`);
    }

    await cdp.evaluate(`(() => {
      const link = Array.from(document.querySelectorAll('a')).find(a => a.textContent.trim() === '返回时间线');
      if (!link) throw new Error('详情页没有保留时间线位置的返回链接');
      const url = new URL(link.href);
      if (url.pathname !== '/timeline') throw new Error('详情页返回链接没有指向时间线');
      const destination = url.searchParams;
      if (destination.get('person') !== ${JSON.stringify(person)} || destination.get('tag') !== ${JSON.stringify(tag)} ||
          destination.get('month') !== ${JSON.stringify(targetMonth)} || destination.get('day') !== ${JSON.stringify(targetDate)} ||
          destination.get('after') !== ${JSON.stringify(targetDate)} || destination.get('before') !== ${JSON.stringify(targetDate)} ||
          destination.get('basis') !== 'occurrence') {
        throw new Error('详情页返回链接没有保留筛选和日期');
      }
      if (destination.get('q') === ${JSON.stringify(unsubmittedQuery)}) throw new Error('详情页返回链接带入了未提交的筛选');
      if (Math.abs(Number(destination.get('scroll')) - ${Number(position)}) > 1) throw new Error('详情页返回链接没有保留滚动位置');
    })()`);
    await clickAndWaitForPathname(cdp, `(() => {
      const link = Array.from(document.querySelectorAll('a')).find(a => a.textContent.trim() === '返回时间线');
      link.click();
    })()`, '/timeline', '返回时间线');
    await waitUntil(cdp, `document.querySelector('#timeline-filters') && ${hasRecordExpression(Number(target.id))}`, '恢复筛选后的时间线');
    const restored = await cdp.evaluate(`(() => {
      const form = document.querySelector('#timeline-filters');
      return {
        person: form.elements.namedItem('person')?.value || '',
        tag: form.elements.namedItem('tag')?.value || '',
        query: form.elements.namedItem('q')?.value || '',
        basis: form.elements.namedItem('basis')?.value || '',
        after: form.elements.namedItem('after')?.value || '',
        before: form.elements.namedItem('before')?.value || '',
        month: document.querySelector('#timeline-month')?.value || '',
        day: document.querySelector('#timeline-day')?.value || '',
        scrollY: window.scrollY,
      };
    })()`);
    if (restored.person !== selectedPerson || restored.tag !== tag || restored.query !== '' || restored.basis !== 'occurrence' ||
        restored.after !== targetDate || restored.before !== targetDate || restored.month !== targetMonth || restored.day !== targetDate) {
      fail(`返回后筛选或日期没有恢复：${JSON.stringify(restored)}`);
    }
    await waitUntil(cdp, `Math.abs(window.scrollY - ${Number(position)}) <= 4`, '恢复时间线滚动位置', 8000);
    console.log(`浏览器冒烟通过：${targetMonth} 月跳转、人物“${person}”和标签“${tag}”筛选、${targetDate} 日跳转、未提交筛选状态隔离、详情返回与滚动位置恢复。`);
  } finally {
    cdp?.close();
    if (browser && browser.exitCode === null) {
      browser.kill('SIGTERM');
      await Promise.race([
        new Promise(resolve => browser.once('exit', resolve)),
        new Promise(resolve => setTimeout(resolve, 3000)),
      ]);
      if (browser.exitCode === null) browser.kill('SIGKILL');
    }
    await rm(profile, { recursive: true, force: true });
  }
}

try {
  const records = await getTimeline();
  const targetData = findTestData(records);
  const chromePath = await findChrome();
  await runBrowser(chromePath, targetData);
} catch (error) {
  console.error(`浏览器冒烟失败：${error.message}`);
  console.error('用法：node scripts/smoke-timeline-browser.mjs [服务地址] [Chrome路径] [--person 人物] [--tag 标签]');
  process.exitCode = 1;
}
