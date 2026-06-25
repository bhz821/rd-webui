"""
RD → Samba 下载管理器 Web UI
Flask app — 列出 RD 文件（分组），勾选下载到 Samba，可删除 RD 种子
"""
import os
import threading
import json
from datetime import datetime
from flask import Flask, render_template_string, request, jsonify

from rd_api import get_all_files, delete_torrent
from downloader import download_file, get_download_status, get_all_statuses, get_samba_free_space, clean_stale_downloads, ensure_stale_cleaner

app = Flask(__name__)

HTML_TEMPLATE = r"""
<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>RD → Samba 下载管理器</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         background: #0f0f13; color: #e1e1e6; padding: 20px; max-width: 1400px; margin: 0 auto; }
  h1 { font-size: 1.4rem; color: #fff; }
  .sub { color: #888; font-size: 0.85rem; margin-bottom: 20px; }

  /* Stats bar */
  .stats { display: flex; gap: 12px; margin-bottom: 16px; flex-wrap: wrap; }
  .stat-card { background: #1a1a24; border-radius: 10px; padding: 12px 18px; flex: 1; min-width: 100px; }
  .stat-card .label { font-size: 0.7rem; color: #888; text-transform: uppercase; }
  .stat-card .value { font-size: 1.2rem; font-weight: 700; margin-top: 2px; }
  .stat-card .value.green { color: #4ade80; }
  .stat-card .value.blue { color: #60a5fa; }
  .stat-card .value.yellow { color: #facc15; }
  .stat-card .value.red { color: #f87171; }

  /* Controls */
  .controls { display: flex; gap: 10px; margin-bottom: 16px; flex-wrap: wrap; align-items: center; }
  .search-box { flex: 1; min-width: 200px; padding: 10px 14px; border-radius: 8px;
                border: 1px solid #333; background: #1a1a24; color: #e1e1e6; font-size: 0.9rem; }
  .search-box:focus { outline: none; border-color: #60a5fa; }
  .filter-btn { padding: 8px 16px; border-radius: 6px; border: 1px solid #333; background: #1a1a24;
                color: #888; font-size: 0.8rem; cursor: pointer; }
  .filter-btn.active { background: #2a5a3a; border-color: #4ade80; color: #4ade80; }
  .filter-btn:hover { border-color: #666; }
  .btn { padding: 9px 18px; border: none; border-radius: 8px; font-size: 0.85rem; cursor: pointer;
         font-weight: 600; transition: all .15s; white-space: nowrap; }
  .btn-primary { background: #4ade80; color: #000; }
  .btn-primary:hover { background: #22c55e; }
  .btn-primary:disabled { background: #2a5a3a; color: #666; cursor: not-allowed; }
  .btn-danger { background: #dc2626; color: #fff; }
  .btn-danger:hover { background: #b91c1c; }
  .btn-danger:disabled { background: #5f1e1e; color: #666; cursor: not-allowed; }
  .btn-warn { background: #d97706; color: #fff; }
  .btn-warn:hover { background: #b45309; }
  .btn-sm { padding: 5px 12px; font-size: 0.75rem; }

  /* Progress bar */
  #progress-bar { height: 3px; background: #333; border-radius: 2px; margin-bottom: 12px; overflow: hidden; display: none; }
  #progress-bar .fill { height: 100%; background: #4ade80; width: 0%; transition: width .3s;
    background-image: linear-gradient(90deg, transparent 25%, rgba(255,255,255,0.1) 50%, transparent 75%);
    background-size: 200% 100%; animation: stripe 1s linear infinite; }
  @keyframes stripe { 0% { background-position: 200% 0; } 100% { background-position: -200% 0; } }

  /* Torrent groups */
  .torrent-group { background: #1a1a24; border-radius: 10px; margin-bottom: 12px; overflow: hidden;
                   border: 1px solid #282830; }
  .torrent-group.completed { border-color: #14532d; }
  .torrent-header {
    display: flex; align-items: center; gap: 12px; padding: 12px 16px;
    cursor: pointer; user-select: none; transition: background .1s;
  }
  .torrent-header:hover { background: #1f1f2c; }
  .torrent-header .arrow { color: #555; transition: transform .2s; font-size: 0.8rem; }
  .torrent-header .arrow.open { transform: rotate(90deg); }
  .torrent-header .t-title { flex: 1; font-weight: 600; font-size: 0.9rem; overflow: hidden;
                             text-overflow: ellipsis; white-space: nowrap; }
  .torrent-header .t-size { color: #888; font-size: 0.8rem; white-space: nowrap; min-width: 60px; text-align: right; }
  .torrent-header .t-status { font-size: 0.75rem; white-space: nowrap; }
  .torrent-header .t-actions { display: flex; gap: 6px; }
  .torrent-body { display: none; }
  .torrent-body.open { display: block; }

  /* File rows inside group */
  .file-row { display: flex; align-items: center; gap: 10px; padding: 8px 16px 8px 40px;
              border-top: 1px solid #282830; }
  .file-row:hover { background: #1f1f2c; }
  .file-check { width: 16px; height: 16px; accent-color: #4ade80; cursor: pointer; flex-shrink: 0; }
  .f-name { flex: 1; font-size: 0.85rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .f-size { color: #888; font-size: 0.8rem; white-space: nowrap; min-width: 60px; text-align: right; }
  .f-cat { display: flex; gap: 2px; }
  .cat-btn { padding: 2px 6px; border-radius: 4px; border: 1px solid #333; background: #1a1a24; cursor: pointer; font-size: 0.85rem; line-height: 1.2; }
  .cat-btn.active { border-color: #4ade80; background: #2a5a3a; }
  .cat-tv.active { border-color: #60a5fa; background: #1e3a5f; }
  .cat-mov.active { border-color: #f59e0b; background: #5f4a1e; }
  .f-status { min-width: 70px; text-align: center; }
  .badge { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 0.7rem; font-weight: 600; }
  .badge-done { background: #14532d; color: #4ade80; }
  .badge-downloading { background: #1e3a5f; color: #60a5fa; animation: pulse 1.5s infinite; }
  .badge-pending { background: #2a2a36; color: #666; }
  .badge-error { background: #5f1e1e; color: #f87171; }
  @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }

  /* Download queue */
  #download-queue { background: #1a1a24; border-radius: 10px; margin-bottom: 12px;
                    border: 1px solid #282830; overflow: hidden; }
  .queue-item { display: flex; align-items: center; gap: 10px; padding: 10px 16px;
                border-bottom: 1px solid #282830; }
  .queue-item:last-child { border-bottom: none; }
  .queue-active { border-left: 3px solid #60a5fa; }
  .queue-error { border-left: 3px solid #f87171; background: #2a1a1a; }
  .queue-icon { font-size: 1rem; flex-shrink: 0; width: 24px; text-align: center; }
  .queue-name { flex: 1; font-size: 0.85rem; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .queue-status { min-width: 100px; text-align: center; }
  .queue-action { flex-shrink: 0; }
  .queue-empty { padding: 16px; text-align: center; color: #555; font-size: 0.85rem; }
  .queue-progress { display: flex; align-items: center; gap: 6px; min-width: 100px; }
  .progress-track { flex: 1; height: 4px; background: #333; border-radius: 2px; overflow: hidden; min-width: 50px; }
  .progress-fill { height: 100%; background: #4ade80; border-radius: 2px; transition: width .5s; }
  .progress-text { font-size: 0.7rem; color: #888; min-width: 36px; text-align: right; white-space: nowrap; }

  /* Empty state */
  .empty { text-align: center; padding: 60px 20px; color: #555; }
  .empty p { margin-top: 8px; }

  .toast { position: fixed; bottom: 24px; right: 24px; padding: 12px 20px; border-radius: 10px;
           background: #1a1a24; color: #e1e1e6; border: 1px solid #333; display: none;
           max-width: 400px; font-size: 0.85rem; z-index: 100; box-shadow: 0 4px 20px rgba(0,0,0,0.4); }
  .toast.show { display: block; animation: fadeInUp .3s; }
  @keyframes fadeInUp { from { opacity: 0; transform: translateY(10px); } to { opacity: 1; transform: translateY(0); } }

  footer { margin-top: 30px; text-align: center; color: #444; font-size: 0.75rem; }

  @media (max-width: 700px) {
    .torrent-header { flex-wrap: wrap; gap: 6px; }
    .torrent-header .t-title { width: 100%; }  /* Force title to full width */
    .torrent-header .t-actions { margin-left: auto; }
    .file-row { padding-left: 20px; flex-wrap: wrap; }
    .f-name { width: 100%; order: -1; }
  }
</style>
</head>
<body>

<h1>📦 RD → Samba 下载管理器</h1>
<p class="sub">RealDebrid 文件 → R3G Samba（{{ free_space }} GB 剩余）</p>

<div class="stats">
  <div class="stat-card"><div class="label">种子数</div><div class="value blue">{{ torrent_count }}</div></div>
  <div class="stat-card"><div class="label">文件总数</div><div class="value blue">{{ total_files }}</div></div>
  <div class="stat-card"><div class="label">已下载</div><div class="value green">{{ done_count }}</div></div>
  <div class="stat-card"><div class="label">下载中</div><div class="value yellow">{{ downloading_count }}</div></div>
  <div class="stat-card"><div class="label">错误</div><div class="value red">{{ error_count }}</div></div>
  <div class="stat-card"><div class="label">剩余空间</div><div class="value green">{{ free_space }} GB</div></div>
</div>

<div id="progress-bar"><div class="fill" id="progress-fill"></div></div>

<div id="download-queue">
  {% for d in active_downloads %}
  <div class="queue-item {{ 'queue-error' if d.status == 'error' else 'queue-active' }}" data-file-key="{{ d.file_key }}">
    <span class="queue-icon">{{ '❌' if d.status == 'error' else '⏳' }}</span>
    <span class="queue-name" title="{{ d.filename }}">{{ d.filename }}</span>
    <span class="queue-status">
      {% if d.status == 'error' %}
      <span class="badge badge-error">{{ d.error }}</span>
      {% else %}
      <span class="badge badge-downloading">下载中...</span>
      {% endif %}
    </span>
    <span class="queue-action">
      {% if d.status == 'error' %}
      <button class="btn btn-primary btn-sm" onclick="retryDownload('{{ d.file_key }}', this)">↻ 重试</button>
      {% endif %}
    </span>
    {% if d.status == 'downloading' %}
    {% set pct = (d.downloaded / d.total_size * 100)|round|int if d.total_size > 0 else 0 %}
    <div class="queue-progress">
      <div class="progress-track"><div class="progress-fill" style="width:{{ pct }}%"></div></div>
      <span class="progress-text">{{ pct }}%</span>
    </div>
    {% endif %}
  </div>
  {% endfor %}
  {% if active_downloads|length == 0 %}
  <div class="queue-empty">暂无活动下载</div>
  {% endif %}
</div>

<div class="controls">
  <input type="text" class="search-box" id="search" placeholder="🔍 搜索文件名/种子名..." oninput="filterAll()">
  <button class="filter-btn active" data-filter="all" onclick="setFilter('all', this)">📋 全部</button>
  <button class="filter-btn" data-filter="pending" onclick="setFilter('pending', this)">⬜ 待下载</button>
  <button class="filter-btn" data-filter="downloading" onclick="setFilter('downloading', this)">⏳ 下载中</button>
  <button class="filter-btn" data-filter="done" onclick="setFilter('done', this)">✅ 已完成</button>
  <button class="btn btn-danger btn-sm" onclick="removeCompleted()">🧹 清理已完成</button>
</div>

<div id="groups">
{% for g in groups %}
<div class="torrent-group {{ 'completed' if g.all_done }}" data-torrent-id="{{ g.torrent_id }}" data-search="{{ g.search_text }}">
  <div class="torrent-header" onclick="toggleGroup(this)">
    <span class="arrow">▶</span>
    <span class="t-title">{{ g.torrent_title }}</span>
    <span class="t-size">{{ g.total_size }}</span>
    <span class="t-status">
      {% if g.all_done %}
      <span class="badge badge-done">✅ 全部已下</span>
      {% elif g.has_downloading %}
      <span class="badge badge-downloading">⏳ 下载中</span>
      {% elif g.has_errors %}
      <span class="badge badge-error">⚠️ 有失败</span>
      {% else %}
      <span class="badge badge-pending">{{ g.pending_count }} 个待下</span>
      {% endif %}
    </span>
    <span class="t-actions">
      <button class="btn btn-primary btn-sm" onclick="event.stopPropagation(); downloadTorrent('{{ g.torrent_id }}')">⇩ 全部下载</button>
      <button class="btn btn-danger btn-sm" onclick="event.stopPropagation(); confirmDeleteTorrent('{{ g.torrent_id }}', '{{ g.torrent_title|e }}')">🗑 删除</button>
    </span>
  </div>
  <div class="torrent-body">
    {% for f in g.files %}
    <div class="file-row" data-file-key="{{ f.file_key }}" data-search="{{ f.search_text }}">
      {% set is_dead = not f.rd_ready and f.rd_status == 'downloaded' %}
      {% set is_processing = not f.rd_ready and f.rd_status != 'downloaded' %}
      <span class="file-check-wrap">
        {% if f.status == 'done' %}
        <span class="badge badge-done">✅</span>
        {% elif f.status == 'downloading' %}
        <span class="badge badge-downloading">⏳</span>
        {% elif is_dead %}
        <span class="badge badge-error">💀</span>
        {% elif is_processing %}
        <span class="badge badge-pending">⏳</span>
        {% else %}
        <input type="checkbox" class="file-check" value="{{ f.file_key }}" data-filename="{{ f.filename }}" data-has-error="{{ '1' if f.status == 'error' else '0' }}">
        {% endif %}
      </span>
      {% set auto_cat = f.auto_cat %}
      <span class="f-name" title="{{ f.filename }}">{{ f.filename }}</span>
      <span class="f-size">{{ f.size_str }}</span>
      <span class="f-cat">
        {% if f.status not in ('done', 'downloading', 'error') and not is_dead and not is_processing %}
        <button class="cat-btn cat-tv {{ 'active' if auto_cat == 'TV' else '' }}" data-cat="TV" onclick="toggleCat(this, '{{ f.file_key }}')">📺</button>
        <button class="cat-btn cat-mov {{ 'active' if auto_cat == 'Movie' else '' }}" data-cat="Movies" onclick="toggleCat(this, '{{ f.file_key }}')">🎬</button>
        {% endif %}
      </span>
      <span class="f-status">
        {% if f.status == 'done' %}
        <span class="badge badge-done">✅</span>
        {% elif f.status == 'downloading' %}
        {% set fp = (f.downloaded / f.total_size * 100)|round|int if f.total_size > 0 else 0 %}
        <div class="file-progress" style="display:flex;align-items:center;gap:4px;">
          <span class="badge badge-downloading" style="min-width:32px;">⏳</span>
          <div class="progress-track" style="width:50px;"><div class="progress-fill" style="width:{{ fp }}%"></div></div>
          <span class="progress-text" style="font-size:0.7rem;">{{ fp }}%</span>
        </div>
        {% elif f.status == 'error' %}
        <button class="btn btn-primary btn-sm" onclick="retryDownload('{{ f.file_key }}')">⬇️ 重新下载</button>
        <span class="badge badge-error" title="{{ f.error }}" style="margin-left:4px;">❌</span>
        {% elif is_dead %}
        <span class="badge badge-error">💀 无下载链接</span>
        {% elif is_processing %}
        <span class="badge badge-pending">⏳ RD 处理中</span>
        {% else %}
        <button class="btn btn-primary btn-sm" onclick="downloadFile('{{ f.file_key }}', null, this.closest('.file-row').querySelector('.cat-btn.active')?.dataset?.cat)">⬇️ 下载</button>
        {% endif %}
      </span>
    </div>
    {% endfor %}
  </div>
</div>
{% endfor %}
{% if groups|length == 0 %}
<div class="empty">
  <div style="font-size: 2rem;">📂</div>
  <p>RD 账号里没有可下载的文件</p>
  <p style="color:#555;">先去 Stremio / RD 网站加些磁力链接吧</p>
</div>
{% endif %}
</div>

<footer>RD Token 仅存本地 · 下载到 ~/r3g_mount/ · 删除种子仅从 RD 移除，已下载文件保留</footer>
<div id="toast" class="toast"></div>

<script>
let currentFilter = 'all';
let downloading = false;

function showToast(msg, type) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.style.borderLeft = type === 'error' ? '4px solid #f87171' : type === 'success' ? '4px solid #4ade80' : '4px solid #60a5fa';
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 4000);
}

function setFilter(f, btn) {
  currentFilter = f;
  document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  filterAll();
}

function filterAll() {
  const q = document.getElementById('search').value.toLowerCase().trim();

  document.querySelectorAll('.torrent-group').forEach(g => {
    const searchText = g.dataset.search.toLowerCase();
    const matchesSearch = !q || searchText.includes(q);

    // Filter check
    let showGroup = matchesSearch;
    if (showGroup && currentFilter !== 'all') {
      const rows = g.querySelectorAll('.file-row');
      let hasMatch = false;
      rows.forEach(r => {
        const cb = r.querySelector('.file-check');
        const errBadge = r.querySelector('.badge-error');
        const doneBadge = r.querySelector('.badge-done');
        const dlBadge = r.querySelector('.badge-downloading');

        if (currentFilter === 'pending' || currentFilter === 'error') {
          if (cb || errBadge) hasMatch = true;
        } else if (currentFilter === 'done' && doneBadge) {
          hasMatch = true;
        } else if (currentFilter === 'downloading' && dlBadge) {
          hasMatch = true;
        }
        // Also check text match
        if (q && !r.dataset.search.toLowerCase().includes(q)) {
          // already filtered via group search
        }
      });
      showGroup = hasMatch;
    }

    g.style.display = showGroup ? '' : 'none';
  });
}

function toggleGroup(header) {
  const body = header.nextElementSibling;
  const arrow = header.querySelector('.arrow');
  body.classList.toggle('open');
  arrow.classList.toggle('open');
}

function setProgress(pct) {
  const bar = document.getElementById('progress-bar');
  const fill = document.getElementById('progress-fill');
  if (pct > 0) { bar.style.display = 'block'; fill.style.width = pct + '%'; }
  else { bar.style.display = 'none'; }
}

/* Retry a failed download */
async function retryDownload(fileKey, btn) {
  // 立刻禁用按钮防止连点
  if (btn) { btn.disabled = true; btn.textContent = '⏳'; }
  // 直接调 downloadFile（download_file 自己会覆盖旧状态）
  downloadFile(fileKey, btn);
}

/* Download a single file */
function toggleCat(btn, fileKey) {
  const row = btn.closest('.file-row');
  row.querySelectorAll('.cat-btn').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
}

function getCat(row) {
  const active = row?.querySelector('.cat-btn.active');
  return active?.dataset?.cat;
}

async function downloadFile(fileKey, btn, cat) {
  if (!btn) btn = typeof event !== 'undefined' ? event.target : null;
  if (!btn) { /* 找不到按钮，直接发请求 */ }
  else { btn.disabled = true; btn.textContent = '⏳'; }
  const row = btn?.closest?.('.file-row');
  const category = cat || getCat(row);
  try {
    const r = await fetch('/download', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({file_key:fileKey, category}) });
    const data = await r.json();
    if (data.ok) showToast(`✅ ${data.filename} 下载已启动`, 'success');
    else showToast(`❌ ${data.filename}: ${data.error}`, 'error');
  } catch(e) { showToast(`❌ 请求失败: ${e.message}`, 'error'); }
  setTimeout(() => location.reload(), 2000);
}

/* Download all files in a torrent */
async function downloadTorrent(torrentId) {
  const group = document.querySelector(`[data-torrent-id="${torrentId}"]`);
  const rows = group.querySelectorAll('.file-row');
  const pending = [];

  rows.forEach(r => {
    const cb = r.querySelector('.file-check');
    if (cb) pending.push(r.dataset.fileKey);
  });

  if (!pending.length) { showToast('这个种子所有文件已下载', 'info'); return; }

  let done = 0, failed = 0;
  for (const fk of pending) {
    showToast(`下载中 ${done+failed+1}/${pending.length}...`);
    setProgress(((done+failed)/pending.length)*100);
    try {
      const r = await fetch('/download', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({file_key:fk}) });
      const data = await r.json();
      if (data.ok) done++; else failed++;
    } catch(e) { failed++; }
  }
  setProgress(100);
  showToast(`✅ 完成: ${done} 成功, ${failed} 失败`, failed ? 'error' : 'success');
  setTimeout(() => location.reload(), 2000);
}

/* Delete torrent from RD — 点完立刻消失 */
function confirmDeleteTorrent(torrentId, title) {
  if (!confirm(`确定从 RD 删除「${title}」？\n\n已下载到 Samba 的文件不受影响。`)) return;
  const group = document.querySelector(`.torrent-group[data-torrent-id="${torrentId}"]`);
  // 立刻淡出
  if (group) { group.style.transition = 'opacity .3s'; group.style.opacity = '0.3'; }

  fetch('/delete_torrent', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({torrent_id:torrentId}) })
    .then(r => r.json())
    .then(d => {
      if (d.ok) {
        // 直接从 DOM 移除
        if (group) group.remove();
        showToast(`✅ 已删除「${title}」`, 'success');
        updateStatsAfterDelete();
      } else {
        showToast(`❌ 删除失败: ${d.error}`, 'error');
        if (group) group.style.opacity = '1';
      }
    })
    .catch(e => {
      showToast(`❌ 网络错误: ${e.message}`, 'error');
      if (group) group.style.opacity = '1';
    });
}

/* 删除后更新统计数字 */
function updateStatsAfterDelete() {
  const remaining = document.querySelectorAll('.torrent-group').length;
  const statEls = document.querySelectorAll('.stat-card .value');
  if (statEls.length >= 2) {
    // 更新种子数（第一个 stat card 的 value）
    statEls[0].textContent = remaining;
  }
}

/* 批量删除已完成种子 — 全部立刻消失 */
function removeCompleted() {
  const completed = document.querySelectorAll('.torrent-group.completed');
  if (!completed.length) { showToast('没有已完成的种子需要清理', 'info'); return; }

  const total = completed.length;
  if (!confirm(`确定从 RD 删除 ${total} 个已完成种子？\n\n已下载到 Samba 的文件不受影响。`)) return;

  // 全部先淡出
  completed.forEach(g => { g.style.transition = 'opacity .3s'; g.style.opacity = '0.3'; });

  let done = 0, failed = 0;
  completed.forEach(g => {
    const tid = g.dataset.torrentId;
    fetch('/delete_torrent', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({torrent_id:tid}) })
      .then(r => r.json())
      .then(d => {
        if (d.ok) { done++; g.remove(); }
        else { failed++; g.style.opacity = '1'; }
        if (done+failed === total) {
          showToast(`✅ 清理完成: ${done} 个成功${failed ? `, ${failed} 个失败` : ''}`, failed ? 'error' : 'success');
          updateStatsAfterDelete();
        }
      })
      .catch(e => { failed++; g.style.opacity = '1'; });
  });
}

/* Lightweight status polling — 只更新状态标记，不跳页面 */
const POLL_INTERVAL = 12000;  // 12s
let pollTimer = null;

function startPolling() {
  if (pollTimer) return;
  pollTimer = setInterval(async () => {
    try {
      const r = await fetch('/api/status');
      const data = await r.json();
      if (!data.ok) return;

      // 检测下载状态变更 → 刷新页面确保按钮正确显示
      const downloading = Object.values(data.statuses).filter(s => s.status === 'downloading').length;
      if (prevDownloadingCount > 0 && downloading === 0) {
        // 下载全部结束了（完成或出错）→ 刷新页面显示最终状态
        location.reload();
        return;
      }
      prevDownloadingCount = downloading;

      // 更新每个文件行的状态标记
      for (const [fk, status] of Object.entries(data.statuses)) {
        const row = document.querySelector(`.file-row[data-file-key="${fk}"]`);
        if (!row) continue;
        updateRowStatus(row, status);
        // 更新队列面板进度
        updateQueueProgress(fk, status);
      }
      // 更新 group header 状态
      updateGroupHeaders(data.group_status);
    } catch(e) { /* silent */ }
  }, POLL_INTERVAL);
}

/* Track previous downloading count to detect state changes */
let prevDownloadingCount = -1;

function updateRowStatus(row, status) {
  const checkWrap = row.querySelector('.file-check-wrap');
  const statusCell = row.querySelector('.f-status');
  if (!checkWrap || !statusCell) return;

  const currentBadge = row.querySelector('.badge');
  if (currentBadge && currentBadge.classList.contains('badge-done') && status.status === 'done') return; // 没变
  if (currentBadge && currentBadge.classList.contains('badge-downloading') && status.status === 'downloading') return;

  // 状态变了 → 更新 DOM
  if (status.status === 'done') {
    checkWrap.innerHTML = '<span class="badge badge-done">✅</span>';
    statusCell.innerHTML = '<span class="badge badge-done">✅</span>';
    // 恢复被隐藏的 checkbox（如果有）
  } else if (status.status === 'downloading') {
    checkWrap.innerHTML = '<span class="badge badge-downloading">⏳</span>';
    const d = status.downloaded || 0;
    const t = status.total_size || 0;
    const p = t > 0 ? Math.min(100, Math.round((d/t)*100)) : 0;
    statusCell.innerHTML = '<div style="display:flex;align-items:center;gap:4px">'
      + '<span class="badge badge-downloading" style="min-width:32px">⏳</span>'
      + '<div class="progress-track" style="width:50px"><div class="progress-fill" style="width:'+p+'%"></div></div>'
      + '<span class="progress-text" style="font-size:0.7rem">'+p+'%</span></div>';
  } else if (status.status === 'error') {
    const errTxt = status.error || '?';
    statusCell.innerHTML = `<span class="badge badge-error" title="${errTxt}">❌</span>`;
  } else if (status.status === 'pending') {
    checkWrap.innerHTML = `<input type="checkbox" class="file-check" value="${row.dataset.fileKey}">`;
    statusCell.innerHTML = `<button class="btn btn-primary btn-sm" onclick="downloadFile('${row.dataset.fileKey}')">⬇️ 下载</button>`;
  } else if (status.status === 'error') {
    statusCell.innerHTML = `<button class="btn btn-primary btn-sm" onclick="retryDownload('${row.dataset.fileKey}')">⬇️ 重新下载</button><span class="badge badge-error" style="margin-left:4px;">❌</span>`;
  }
}

function updateQueueProgress(fk, status) {
  const queueItem = document.querySelector(`.queue-item[data-file-key="${fk}"]`);
  if (!queueItem) return;
  const fill = queueItem.querySelector('.progress-fill');
  const text = queueItem.querySelector('.progress-text');
  if (!fill || !text) return;
  const downloaded = status.downloaded || 0;
  const total = status.total_size || 0;
  if (total > 0) {
    const pct = Math.min(100, Math.round((downloaded / total) * 100));
    fill.style.width = pct + '%';
    text.textContent = pct + '%';
  }
}

function updateGroupHeaders(groupStatus) {
  for (const [tid, info] of Object.entries(groupStatus)) {
    const group = document.querySelector(`.torrent-group[data-torrent-id="${tid}"]`);
    if (!group) continue;
    const badge = group.querySelector('.t-status .badge') || group.querySelector('.t-status');
    const actions = group.querySelector('.t-actions');
    if (info.all_done) {
      group.classList.add('completed');
      if (badge) badge.outerHTML = '<span class="badge badge-done">✅ 全部已下</span>';
    } else if (info.downloading > 0) {
      group.classList.remove('completed');
      if (badge) badge.outerHTML = '<span class="badge badge-downloading">⏳ 下载中</span>';
    } else if (info.errors > 0) {
      group.classList.remove('completed');
      if (badge) badge.outerHTML = '<span class="badge badge-error">⚠️ 有失败</span>';
    } else {
      group.classList.remove('completed');
      if (badge) badge.outerHTML = `<span class="badge badge-pending">${info.pending} 个待下</span>`;
    }
  }
}

/* Start polling if there are active or errored downloads */
{% if has_active_downloads or has_errors %}
startPolling();
{% endif %}
</script>
</body>
</html>
"""


def build_groups():
    """将文件按 torrent 分组"""
    # 每次构建前清理 stale 状态
    clean_stale_downloads()

    try:
        from rd_api import get_all_files
        rd_files = get_all_files()
    except Exception as e:
        return [], [], f"RD API 错误: {e}"

    statuses = get_all_statuses()

    # 构建活动下载列表
    active_downloads = []
    for file_key, s in statuses.items():
        if s.get("status") in ("downloading", "error"):
            # 从 RD 文件列表找对应的文件名
            fname = file_key  # fallback
            for f in rd_files:
                if f"{f['torrent_id']}_{f['file_id'] if f['file_id'] else '0'}" == file_key:
                    fname = f["filename"]
                    break
            active_downloads.append({
                "file_key": file_key,
                "filename": fname,
                "status": s.get("status"),
                "error": s.get("error", ""),
                "downloaded": s.get("downloaded", 0),
                "total_size": s.get("total_size", 0),
            })

    # 按 torrent_id 分组
    torrent_map = {}
    for f in rd_files:
        tid = f["torrent_id"]
        if tid not in torrent_map:
            torrent_map[tid] = {
                "torrent_id": tid,
                "torrent_title": f["torrent_title"],
                "files": [],
                "total_bytes": 0,
            }
        file_key = f"{tid}_{f['file_id'] if f['file_id'] else '0'}"
        s = statuses.get(file_key, {})
        import re
        auto_cat = "TV" if re.search(r'S\d{2}E\d{2}', f["filename"], re.IGNORECASE) else "Movies"
        entry = {
            "file_key": file_key,
            "file_id": f["file_id"],
            "filename": f["filename"],
            "bytes": f["bytes"],
            "size_str": f["size_str"],
            "status": s.get("status", "pending"),
            "error": s.get("error", ""),
            "rd_ready": f.get("rd_ready", True),
            "rd_status": f.get("rd_status", "downloaded"),
            "auto_cat": auto_cat,
            "downloaded": s.get("downloaded", 0),
            "total_size": s.get("total_size", 0),
            "search_text": f"{f['filename'].lower()} {f['torrent_title'].lower()}",
        }
        torrent_map[tid]["files"].append(entry)
        torrent_map[tid]["total_bytes"] += f["bytes"]

    groups = []
    for tid, g in torrent_map.items():
        files = g["files"]
        files.sort(key=lambda x: x["filename"].lower())

        done_count = sum(1 for f in files if f["status"] == "done")
        downloading_count = sum(1 for f in files if f["status"] == "downloading")
        error_count = sum(1 for f in files if f["status"] == "error")
        pending_count = sum(1 for f in files if f["status"] == "pending")
        all_done = done_count == len(files) and len(files) > 0

        search_terms = set()
        search_terms.add(g["torrent_title"].lower())
        for f in files:
            search_terms.add(f["search_text"])
            search_terms.add(f["filename"].lower())

        groups.append({
            "torrent_id": tid,
            "torrent_title": g["torrent_title"],
            "total_size": sum(f["bytes"] for f in files),
            "total_size_str": _fmt_size(sum(f["bytes"] for f in files)),
            "files": files,
            "done_count": done_count,
            "downloading_count": downloading_count,
            "error_count": error_count,
            "pending_count": pending_count,
            "all_done": all_done,
            "has_downloading": downloading_count > 0,
            "has_errors": error_count > 0,
            "search_text": " ".join(sorted(search_terms)),
        })

    # 稳定排序：按种子标题字母序（不动了）
    groups.sort(key=lambda g: g["torrent_title"].lower())
    return groups, active_downloads, None


def _fmt_size(b):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} PB"


@app.route("/")
def index():
    groups, active_downloads, error = build_groups()

    total_files = sum(len(g["files"]) for g in groups)
    done_count = sum(g["done_count"] for g in groups)
    downloading_count = sum(g["downloading_count"] for g in groups)
    error_count = sum(g["error_count"] for g in groups)
    free = get_samba_free_space()

    return render_template_string(
        HTML_TEMPLATE,
        groups=groups,
        active_downloads=active_downloads,
        torrent_count=len(groups),
        total_files=total_files,
        done_count=done_count,
        downloading_count=downloading_count,
        error_count=error_count,
        free_space=free or "?",
        has_active_downloads=(downloading_count > 0 or error_count > 0),
        has_errors=error_count > 0,
    )


@app.route("/download", methods=["POST"])
def download():
    """后台下载单个文件"""
    data = request.get_json()
    file_key = data.get("file_key")
    if not file_key:
        return jsonify({"ok": False, "error": "缺少 file_key"}), 400

    parts = file_key.split("_")
    torrent_id = parts[0]
    file_id = parts[1] if len(parts) > 1 and parts[1] != "0" else None

    # 从 RD API 获取文件链接
    try:
        from rd_api import torrent_info
        info = torrent_info(torrent_id)

        # 获取文件对应的下载链接（文件按顺序对应 links，不用 id 当索引）
        from rd_api import _VIDEO_EXTS, _SUB_EXTS
        all_files = info.get("files", [])
        all_links = info.get("links", [])

        if file_id:
            # 多文件种子：按视频/字幕文件顺序匹配 links
            link_idx = 0
            filename = None
            link = None
            for f in all_files:
                fname = f.get("path", f.get("filename", f"file_{f['id']}"))
                ext = os.path.splitext(fname)[1].lower()
                if ext not in _VIDEO_EXTS and ext not in _SUB_EXTS:
                    continue
                if fname.lower().startswith("sample"):
                    continue
                if str(f["id"]) == str(file_id):
                    filename = fname
                    link = all_links[link_idx] if link_idx < len(all_links) else None
                    break
                link_idx += 1
            if not filename:
                return jsonify({"ok": False, "error": "在 RD 中找不到该文件"}), 404
        else:
            # 单文件种子
            filename = info.get("filename", f"torrent_{torrent_id}")
            link = all_links[0] if all_links else None

        if not link:
            return jsonify({"ok": False, "error": "RD 正在处理这个种子，还没准备好下载链接，等几分钟刷新后再试"}), 400

    except Exception as e:
        return jsonify({"ok": False, "error": f"获取文件信息失败: {e}"}), 500

    # 立即标记为 downloading（避免 race condition）
    from downloader import mark_started
    fk = f"{torrent_id}_{file_id if file_id else '0'}"
    mark_started(fk)

    # 后台线程实际下载
    category = data.get("category")
    def _run():
        download_file(link, filename, torrent_id, file_id, category=category)

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()

    return jsonify({"ok": True, "filename": filename, "message": "下载已启动"})


@app.route("/delete_torrent", methods=["POST"])
def delete_rd_torrent():
    """从 RD 删除种子"""
    data = request.get_json()
    torrent_id = data.get("torrent_id")
    if not torrent_id:
        return jsonify({"ok": False, "error": "缺少 torrent_id"}), 400
    try:
        delete_torrent(torrent_id)
        return jsonify({"ok": True})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.route("/clear_status", methods=["POST"])
def clear_status():
    data = request.get_json()
    file_key = data.get("file_key")
    if not file_key:
        return jsonify({"ok": False}), 400
    from downloader import _load_status, _save_status
    s = _load_status()
    if file_key in s:
        del s[file_key]
        _save_status(s)
    return jsonify({"ok": True})


@app.route("/api/files")
def api_files():
    """返回 JSON 格式的文件列表"""
    groups, _, error = build_groups()
    if error:
        return jsonify({"ok": False, "error": error}), 500
    return jsonify({"ok": True, "groups": groups})


@app.route("/api/status")
def api_status():
    """返回轻量级状态变更（用于 AJAX 轮询，不返回整个文件列表）"""
    from downloader import get_all_statuses
    statuses = get_all_statuses()

    # 同时返回每个 group 的汇总状态
    groups, _, _ = build_groups()
    group_status = {}
    for g in groups:
        group_status[g["torrent_id"]] = {
            "all_done": g["all_done"],
            "downloading": g["downloading_count"],
            "errors": g["error_count"],
            "pending": g["pending_count"],
        }

    return jsonify({
        "ok": True,
        "statuses": {k: v for k, v in statuses.items()},
        "group_status": group_status,
    })


def _warm_cache():
    """后台预热 RD API 缓存"""
    import time, logging
    log = logging.getLogger("warm")
    log.info("后台预热 RD API 缓存...")
    try:
        from rd_api import get_all_files
        t0 = time.time()
        get_all_files()
        log.info(f"缓存预热完成，耗时 {time.time()-t0:.0f}s")
    except Exception as e:
        log.warning(f"缓存预热失败: {e}")


if __name__ == "__main__":
    os.makedirs(os.path.expanduser("~/r3g_mount"), exist_ok=True)

    import subprocess, logging
    logging.basicConfig(level=logging.INFO)

    # 清理陈旧下载 + 启动后台 stale cleaner
    from downloader import clean_stale_downloads, ensure_stale_cleaner, _load_status, _save_status
    clean_stale_downloads()
    # 强制标记所有剩余 downloading 为错误（它们的线程已随旧进程死亡）
    s = _load_status()
    changed = False
    for k, v in list(s.items()):
        if v.get("status") == "downloading":
            s[k] = {**v, "status": "error", "error": "进程重启，下载线程已终止", "completed": datetime.now().isoformat()}
            changed = True
    if changed:
        _save_status(s)
        print(f"⚠️ 标记 {changed} 个中断的下载为错误")
    ensure_stale_cleaner()

    # 后台预热
    threading.Thread(target=_warm_cache, daemon=True).start()

    ip = "localhost"
    try:
        ip = subprocess.check_output(
            ["sh", "-c", "ifconfig | grep 'inet ' | grep -v 127.0.0.1 | awk '{print $2}' | head -1"]
        ).decode().strip()
    except Exception:
        pass

    port = int(os.environ.get("PORT", 5100))
    print(f"🚀 RD → Samba Web UI 启动中...")
    print(f"   访问地址: http://localhost:{port}")
    if ip and ip != "localhost":
        print(f"   局域网访问: http://{ip}:{port}")
    print(f"   缓存预热中（首次 ~30s，之后秒开）...")
    app.run(host="0.0.0.0", port=port, debug=False, threaded=True)
