#!/usr/bin/env python3
"""
AIM-65 NEO Dark-Theme Logic Analyzer & 65C816 Bus Decoder Web UI.
Usage: python3 tools/teensy_trace_gui.py [--port 8765] [--trace build/sample_boot.neotrace]
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Dict

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from tools.teensy_trace.decoder_65816 import decode_trace
from tools.teensy_trace.revb_format import load_neotrace, save_neotrace, unpack_sample, SAMPLE_SIZE
from tools.teensy_trace.sim_capture import LiveSimSession, capture_from_simulator
from tools.teensy_trace.symbols import SymbolTable

STATE: Dict[str, Any] = {
    "symbols": SymbolTable(REPO_ROOT),
    "sim": None,
    "meta": {},
    "decoded": {"cycles": [], "instructions": [], "spans": [], "trig_idx": 0, "total_cycles": 0},
}

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>AIM-65 NEO Logic Analyzer & 65C816 Bus Decoder</title>
<style>
  :root {
    --bg: #0d1117; --panel: #161b22; --panel2: #1c2128; --border: #30363d;
    --text: #e6edf3; --muted: #8b949e; --cyan: #58a6ff; --green: #3fb950;
    --amber: #d29922; --red: #f85149; --purple: #bc8cff; --gold: #e3b341;
  }
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--text); font: 13px/1.4 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; height: 100vh; display: flex; flex-direction: column; overflow: hidden; }
  .toolbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 8px 12px; background: var(--panel); border-bottom: 1px solid var(--border); }
  .brand { font-weight: 700; color: var(--cyan); letter-spacing: .4px; margin-right: 8px; }
  label { color: var(--muted); font-size: 12px; display: flex; align-items: center; gap: 4px; }
  input, select, button { background: var(--bg); color: var(--text); border: 1px solid var(--border); border-radius: 5px; padding: 4px 8px; font: 12px ui-monospace, SFMono-Regular, Menlo, monospace; }
  button { background: #21262d; cursor: pointer; font-weight: 600; }
  button:hover { border-color: var(--cyan); color: var(--cyan); }
  button.primary { background: #1f6feb; border-color: #388bfd; color: #fff; }
  button.primary:hover { background: #388bfd; color: #fff; }
  .status { margin-left: auto; font: 12px ui-monospace, monospace; color: var(--muted); }
  .canvas-wrap { background: #0a0e14; border-bottom: 1px solid var(--border); position: relative; }
  canvas { display: block; width: 100%; cursor: crosshair; }
  .section-bar { display: flex; align-items: center; gap: 10px; padding: 4px 12px; background: var(--panel2); border-bottom: 1px solid var(--border); font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: .6px; }
  .main-split { flex: 1; display: grid; grid-template-columns: 1.5fr 1fr; min-height: 0; }
  .pane { display: flex; flex-direction: column; min-height: 0; border-right: 1px solid var(--border); }
  .pane:last-child { border-right: none; }
  .scroll { flex: 1; overflow: auto; font: 12px/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; }
  table { width: 100%; border-collapse: collapse; }
  th { position: sticky; top: 0; background: var(--panel); color: var(--muted); text-align: left; padding: 4px 8px; border-bottom: 1px solid var(--border); font-weight: 600; }
  td { padding: 2px 8px; border-bottom: 1px solid #1b2028; white-space: nowrap; }
  tr:hover { background: #1c2430; }
  tr.sel { background: #1f334d !important; }
  tr.trig { background: #2d1e12; }
  tr.lbl-row { background: #131922; border-top: 1px solid #30363d; }
  tr.lbl-row:hover { background: #131922; }
  tr.lbl-row td { color: var(--gold); font-weight: 700; padding: 5px 8px 3px 8px; letter-spacing: .3px; }
  .c-op { color: var(--cyan); font-weight: 600; }
  .c-r { color: var(--green); }
  .c-w { color: var(--amber); font-weight: 600; }
  .c-emu { color: var(--purple); }
  .c-sym { color: var(--gold); }
  .c-muted { color: var(--muted); }
  .badge { display: inline-block; padding: 0 5px; border-radius: 3px; font-size: 10px; background: #21262d; border: 1px solid var(--border); }
  .inspector { padding: 10px 12px; font: 12px/1.6 ui-monospace, monospace; overflow: auto; flex: 1; }
  .kv { display: grid; grid-template-columns: 110px 1fr; gap: 4px 8px; margin-bottom: 12px; }
  .kv div:nth-child(odd) { color: var(--muted); }
  .right-split { display: flex; flex-direction: column; min-height: 0; }
  .inspector { flex: 0 0 42%; border-bottom: 1px solid var(--border); }
  .term-box { flex: 1; background: #070a0f; color: #3fb950; font: 12px/1.35 ui-monospace, SFMono-Regular, Menlo, monospace; padding: 8px 10px; overflow: auto; white-space: pre-wrap; outline: none; cursor: text; }
  .term-box:focus { box-shadow: inset 0 0 0 1px var(--cyan); }
  .term-cursor { display: none; width: 8px; height: 1.1em; background: #3fb950; vertical-align: text-bottom; margin-left: 1px; animation: termBlink 1s steps(1, end) infinite; }
  .term-box:focus .term-cursor { display: inline-block; }
  @keyframes termBlink { 0%, 49% { opacity: 1; } 50%, 100% { opacity: 0; } }
</style>
</head>
<body>
<div class="toolbar">
  <span class="brand">AIM-65 NEO // LOGIC ANALYZER</span>
  <label>Trigger <input id="trig" placeholder="symbol or 20:E000" size="16"></label>
  <label>Type <select id="ttype"><option value="OP" selected>OP</option><option value="ANY">ANY</option><option value="R">R</option><option value="W">W</option></select></label>
  <label>Samples <input id="samples" value="2048" size="5"></label>
  <label>Sim Cmd <input id="simcmd" placeholder="(cold boot)" size="10"></label>
  <button class="primary" onclick="runSim()">▶ Sim Capture</button>
  <span class="status" id="status">Ready</span>
</div>

<div class="section-bar">
  <span>Waveform &amp; Timeline</span>
  <button onclick="jumpTrigger()" title="Jump to Trigger">⏮ Trig</button>
  <button onclick="panBy(-0.75)" title="Page Left">◀◀</button>
  <button onclick="panBy(-0.2)" title="Step Left (←)">◀</button>
  <button onclick="panBy(0.2)" title="Step Right (→)">▶</button>
  <button onclick="panBy(0.75)" title="Page Right">▶▶</button>
  <span style="width:8px"></span>
  <button onclick="zoomBy(0.75)" title="Zoom Out">− Zoom</button>
  <button onclick="zoomBy(1.33)" title="Zoom In">+ Zoom</button>
  <button onclick="zoomReset()" title="Default Zoom (64px)">1:1</button>
  <button onclick="zoomFit()" title="Fit Entire Capture">Fit</button>
  <span style="margin-left:auto" id="cursorInfo"></span>
</div>
<div class="canvas-wrap"><canvas id="wave" height="190"></canvas></div>

<div class="section-bar"><span>Subroutine Timeline / Flamegraph (JSR / JSL ↔ RTS / RTL)</span></div>
<div class="canvas-wrap"><canvas id="flame" height="86"></canvas></div>

<div class="main-split">
  <div class="pane">
    <div class="section-bar" style="text-transform:none;gap:8px;padding:6px 10px">
      <span id="tableTitle" style="text-transform:uppercase;margin-right:6px">Decoded 65C816 Instructions</span>
      <label>Search <input id="search" placeholder="addr / sym / mnem" size="18" oninput="updateSearch()" onkeydown="if(event.key==='Enter'){event.preventDefault();stepSearch(event.shiftKey?-1:1);}"></label>
      <button onclick="stepSearch(-1)" title="Previous match (Shift+Enter)">◀</button>
      <button onclick="stepSearch(1)" title="Next match (Enter)">▶</button>
      <span id="searchCount" class="c-muted" style="font-size:11px;min-width:46px"></span>
      <label style="margin-left:auto">Filter <input id="filter" placeholder="narrow rows..." size="14" oninput="renderTable()"> <span style="display:inline-flex;gap:4px;margin-left:8px"><button onclick="setView('disasm')" id="btnDis">Disasm</button>
  <button onclick="setView('cycles')" id="btnCyc">Cycles</button></span></label>
    </div>
    <div class="scroll" id="tableWrap"><table><thead id="thead"></thead><tbody id="tbody"></tbody></table></div>
  </div>
  <div class="pane right-split">
    <div class="section-bar"><span>Cycle &amp; Symbol Inspector</span></div>
    <div class="inspector" id="inspector">Click any cycle or instruction to inspect.</div>
    <div class="section-bar" style="gap:8px">
      <span>AIM-65 NEO Terminal (Click &amp; Type)</span>
      <button onclick="resetTerm()" style="margin-left:auto;padding:1px 7px">↻ Reset NEO</button>
    </div>
    <div class="term-box" id="terminal" tabindex="0" title="Click here and type to send keys to the AIM-65 NEO"></div>
  </div>
</div>

<script>
function setHtml(id, html) {
  const el = document.getElementById(id);
  if (!el) {
    console.warn('Missing DOM element for innerHTML:', id);
    return null;
  }
  if (el) el.innerHTML = html;
  return el;
}

let DATA = null;
let VIEW = 'disasm';
let startCyc = 0, zoom = 64; // pixels per cycle
let selIdx = 0, curB = null;
let searchMatches = [], searchPos = -1;
let dragging = false, dragX = 0, dragStart = 0;

async function fetchTrace() {
  const r = await fetch('/api/trace');
  const res = await r.json();
  if (!r.ok || res.error) {
    document.getElementById('status').textContent = 'Error: ' + (res.error || r.status);
    return;
  }
  DATA = res;
  startCyc = Math.max(0, (DATA.trig_idx || 0) - 4);
  selIdx = DATA.trig_idx || 0;
  document.getElementById('status').textContent =
    `${DATA.total_cycles} cycles | ${DATA.instructions.length} insts | trig @ #${DATA.trig_idx} (${DATA.meta.cmd || ''})`;
  renderAll();
}

let lastCaptureSeq = 0;

async function armTrigger() {
  const st = document.getElementById('status');
  const trigVal = document.getElementById('trig').value.trim();
  const body = {
    trigger: trigVal,
    trigger_type: document.getElementById('ttype').value,
    samples: parseInt(document.getElementById('samples').value || '2048', 10)
  };
  const r = await fetch('/api/arm', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
  });
  const res = await r.json();
  if (!r.ok || res.error) {
    st.style.color = '#f85149';
    st.textContent = 'Error: ' + (res.error || r.status);
    return;
  }
  if (res.captured) {
    await loadLatestCapture(res.captured);
  } else {
    st.style.color = '#e3b341';
    st.textContent = `ARMED on ${res.arm_label} — type in AIM-65 Terminal to trigger!`;
    const _ba = document.getElementById('btn-arm'); if (_ba) _ba.textContent = '⏹ Armed (' + res.arm_label + ')';
  }
}

async function loadLatestCapture(res) {
  DATA = res;
  if (res.capture_seq) lastCaptureSeq = res.capture_seq;
  document.getElementById('filter').value = '';
  const _ba = document.getElementById('btn-arm'); if (_ba) _ba.innerHTML = '&#127919; Arm Trigger';
  const st = document.getElementById('status');
  st.style.color = DATA.meta.triggered === false ? '#f85149' : '#3fb950';
  const lbl = DATA.meta.trigger_label ? ` (${DATA.meta.trigger_label})` : '';
  st.textContent =
    `Captured ${DATA.total_cycles} cycles | ${DATA.instructions.length} insts | ${DATA.meta.triggered === false ? 'TRIGGER NOT HIT' : 'trig @ #' + DATA.trig_idx + lbl}`;
  startCyc = Math.max(0, (DATA.trig_idx || 0) - 4);
  selIdx = DATA.trig_idx || 0;
  renderAll();
  selectCycle(DATA.trig_idx || 0, true);
}

async function runSim(resetFirst = true) {
  const st = document.getElementById('status');
  st.style.color = '#e3b341';
  st.textContent = resetFirst ? 'Resetting NEO & capturing...' : 'Capturing...';
  try {
    const body = {
      trigger: document.getElementById('trig').value,
      trigger_type: document.getElementById('ttype').value,
      samples: parseInt(document.getElementById('samples').value || '2048', 10),
      cmd: document.getElementById('simcmd').value || null,
      reset: resetFirst
    };
    const r = await fetch('/api/sim_capture', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
    });
    const res = await r.json();
    if (!r.ok || res.error) {
      st.style.color = '#f85149';
      st.textContent = 'Error: ' + (res.error || r.status);
      return;
    }
    await loadLatestCapture(res);
    await pollTerm();
  } catch (err) {
    st.style.color = '#f85149';
    st.textContent = 'Capture failed: ' + err;
  }
}

function renderTermText(el, text) {
  let out = el.querySelector('.term-out');
  let cur = el.querySelector('.term-cursor');
  if (!out || !cur) {
    el.innerHTML = '<span class="term-out"></span><span class="term-cursor"></span>';
    out = el.querySelector('.term-out');
    cur = el.querySelector('.term-cursor');
  }
  out.textContent = text;
  el.scrollTop = el.scrollHeight;
}

async function syncTermState(j) {
  const el = document.getElementById('terminal');
  if (el && j.text !== undefined) {
    renderTermText(el, j.text);
  }
  if (j.capture_seq && j.capture_seq > lastCaptureSeq) {
    lastCaptureSeq = j.capture_seq;
    const tr = await fetch('/api/trace');
    const td = await tr.json();
    await loadLatestCapture(td);
  }
}

async function pollTerm() {
  try {
    const r = await fetch('/api/term');
    const j = await r.json();
    await syncTermState(j);
  } catch (e) {}
}

async function resetTerm() {
  const r = await fetch('/api/term/reset', { method: 'POST' });
  const j = await r.json();
  await syncTermState(j);
}

async function sendTermKey(ch) {
  const r = await fetch('/api/term/send', {
    method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ text: ch })
  });
  const j = await r.json();
  await syncTermState(j);
}

function setView(v) {
  VIEW = v;
  document.getElementById('tableTitle').textContent = v === 'disasm' ? 'Decoded 65C816 Instructions' : 'Raw Bus Cycles';
  renderTable();
  updateSearch(false);
}

function updateSearch(jump = true) {
  const q = (document.getElementById('search').value || '').trim().toLowerCase();
  const cntEl = document.getElementById('searchCount');
  searchMatches = [];
  searchPos = -1;
  if (!DATA || !q) { cntEl.textContent = ''; return; }
  if (VIEW === 'disasm') {
    DATA.instructions.forEach(r => {
      if (r.pc_str.toLowerCase().includes(q) || r.text.toLowerCase().includes(q) ||
          r.sym.toLowerCase().includes(q) || r.bus_str.toLowerCase().includes(q) ||
          r.note.toLowerCase().includes(q)) {
        searchMatches.push(r.idx);
      }
    });
  } else {
    DATA.cycles.forEach(c => {
      const hex = c.data.toString(16).padStart(2, '0');
      if (c.addr.toLowerCase().includes(q) || c.region.toLowerCase().includes(q) ||
          c.sym.toLowerCase().includes(q) || c.type.toLowerCase().includes(q) ||
          hex.includes(q)) {
        searchMatches.push(c.idx);
      }
    });
  }
  if (!searchMatches.length) {
    cntEl.textContent = '0/0';
    return;
  }
  if (jump) {
    searchPos = 0;
    cntEl.textContent = `1/${searchMatches.length}`;
    selectCycle(searchMatches[0], true);
  } else {
    cntEl.textContent = `${searchMatches.length} hits`;
  }
}

function stepSearch(dir) {
  if (!searchMatches.length) return;
  searchPos = (searchPos + dir + searchMatches.length) % searchMatches.length;
  document.getElementById('searchCount').textContent = `${searchPos + 1}/${searchMatches.length}`;
  selectCycle(searchMatches[searchPos], true);
}

function renderAll() { renderWave(); renderFlame(); renderTable(); renderInspector(); }

function renderWave() {
  const cv = document.getElementById('wave');
  const W = cv.width = cv.clientWidth;
  const H = cv.height;
  const ctx = cv.getContext('2d');
  ctx.fillStyle = '#0a0e14'; ctx.fillRect(0, 0, W, H);
  if (!DATA || !DATA.cycles.length) return;

  const lblW = 78;
  const cycs = DATA.cycles;
  const visCount = Math.ceil((W - lblW) / zoom) + 1;
  const i0 = Math.max(0, Math.floor(startCyc));
  const i1 = Math.min(cycs.length, i0 + visCount);

  const tracks = [
    { name: 'SYS_PH2', y: 18, h: 16, type: 'clk' },
    { name: 'RWB',     y: 42, h: 14, type: 'bit', fn: c => c.rw === 'R' ? 1 : 0, col: '#3fb950' },
    { name: 'E_Flag',  y: 64, h: 14, type: 'bit', fn: c => c.emu, col: '#bc8cff' },
    { name: '/ROM_CS', y: 86, h: 14, type: 'bit', fn: c => c.rom_cs ? 0 : 1, col: '#58a6ff' },
    { name: 'Addr24',  y: 108, h: 20, type: 'bus', fn: c => c.addr, col: '#30363d' },
    { name: 'Data',    y: 134, h: 20, type: 'bus', fn: c => c.data.toString(16).toUpperCase().padStart(2,'0'), col: '#263342' },
    { name: 'Type',    y: 160, h: 20, type: 'type' }
  ];

  // Grid & labels
  ctx.font = '11px ui-monospace, monospace';
  tracks.forEach(t => {
    ctx.fillStyle = '#8b949e';
    ctx.fillText(t.name, 8, t.y + t.h - 3);
    ctx.strokeStyle = '#161b22';
    ctx.beginPath(); ctx.moveTo(lblW, t.y + t.h + 3); ctx.lineTo(W, t.y + t.h + 3); ctx.stroke();
  });

  for (let i = i0; i < i1; i++) {
    const c = cycs[i];
    const x = lblW + (i - startCyc) * zoom;
    if (i === DATA.trig_idx) {
      ctx.fillStyle = 'rgba(210,153,34,0.16)'; ctx.fillRect(x, 0, zoom, H);
    }
    if (i === selIdx) {
      ctx.fillStyle = 'rgba(88,166,255,0.20)'; ctx.fillRect(x, 0, zoom, H);
    }
    // SYS_PH2 clock
    ctx.strokeStyle = '#58a6ff'; ctx.beginPath();
    ctx.moveTo(x, 34); ctx.lineTo(x + zoom*0.5, 34); ctx.lineTo(x + zoom*0.5, 18); ctx.lineTo(x + zoom, 18); ctx.lineTo(x + zoom, 34);
    ctx.stroke();

    // Digital bit tracks
    tracks.filter(t => t.type === 'bit').forEach(t => {
      const v = t.fn(c);
      const yy = v ? t.y : t.y + t.h;
      ctx.strokeStyle = t.col; ctx.beginPath();
      ctx.moveTo(x, yy); ctx.lineTo(x + zoom, yy); ctx.stroke();
    });

    // Bus boxes
    if (zoom >= 14) {
      ctx.fillStyle = '#161b22'; ctx.strokeStyle = '#30363d';
      ctx.fillRect(x+1, 108, zoom-2, 19); ctx.strokeRect(x+1, 108, zoom-2, 19);
      ctx.fillStyle = '#1b2430';
      ctx.fillRect(x+1, 134, zoom-2, 19); ctx.strokeRect(x+1, 134, zoom-2, 19);

      const tc = c.type === 'OP' ? '#1f4b7a' : (c.rw === 'W' ? '#5c3c10' : '#1b3b2b');
      ctx.fillStyle = tc; ctx.fillRect(x+1, 160, zoom-2, 19);

      ctx.save();
      ctx.beginPath(); ctx.rect(x + 2, 108, Math.max(0, zoom - 4), 72); ctx.clip();
      ctx.fillStyle = '#e6edf3';
      if (zoom >= 56) ctx.fillText(c.addr, x + 4, 121);
      else if (zoom >= 34) ctx.fillText(c.addr.slice(3), x + 4, 121);
      if (zoom >= 22) {
        ctx.fillText('$' + c.data.toString(16).toUpperCase().padStart(2,'0'), x + 4, 147);
        ctx.fillText(c.type, x + 4, 173);
      }
      ctx.restore();
    }
  }
  // Cursor B
  if (curB !== null) {
    const xb = lblW + (curB - startCyc) * zoom;
    ctx.strokeStyle = '#f85149'; ctx.beginPath(); ctx.moveTo(xb, 0); ctx.lineTo(xb, H); ctx.stroke();
    const d = curB - selIdx;
    const us = (Math.abs(d) / (DATA.meta.clock_mhz || 4.0)).toFixed(2);
    document.getElementById('cursorInfo').textContent = `A=#${selIdx}  B=#${curB}  Δ=${d} cyc (${us} µs @ ${DATA.meta.clock_mhz||4} MHz)`;
  } else {
    document.getElementById('cursorInfo').textContent = `Cursor A=#${selIdx}`;
  }
}

function renderFlame() {
  const cv = document.getElementById('flame');
  const W = cv.width = cv.clientWidth;
  const H = cv.height;
  const ctx = cv.getContext('2d');
  ctx.fillStyle = '#0d1117'; ctx.fillRect(0, 0, W, H);
  if (!DATA || !DATA.spans.length) return;
  const lblW = 78;
  const colors = ['#1f6feb', '#238636', '#8957e5', '#9e6a03', '#da3633', '#0969da'];
  ctx.font = '11px ui-monospace, monospace';
  DATA.spans.forEach(s => {
    const x1 = lblW + (s.start - startCyc) * zoom;
    const x2 = lblW + (s.end + 1 - startCyc) * zoom;
    if (x2 < lblW || x1 > W) return;
    const y = 6 + (s.depth % 4) * 19;
    const w = Math.max(2, x2 - x1 - 1);
    ctx.fillStyle = colors[s.depth % colors.length];
    ctx.fillRect(Math.max(lblW, x1), y, w, 16);
    if (w > 34) {
      ctx.fillStyle = '#fff';
      ctx.fillText(s.name.slice(0, Math.floor(w / 7)), Math.max(lblW, x1) + 4, y + 12);
    }
  });
}

function renderTable() {
  if (!DATA) return;
  const q = document.getElementById('filter').value.trim().toLowerCase();
  const thead = document.getElementById('thead');
  const tbody = document.getElementById('tbody');
  if (VIEW === 'disasm') {
    if (thead) thead.innerHTML = '<tr><th>Rel</th><th>Mode</th><th>PC</th><th>Label</th><th>Bytes</th><th>Instruction</th><th>Bus Activity</th><th>Target / Note</th></tr>';
    const rows = DATA.instructions.filter(r => !q ||
      r.pc_str.toLowerCase().includes(q) || r.text.toLowerCase().includes(q) ||
      r.sym.toLowerCase().includes(q) || r.bus_str.toLowerCase().includes(q) || r.note.toLowerCase().includes(q)
    ).slice(0, 600);
    tbody.innerHTML = rows.map(r => {
      const isSel = selIdx >= r.idx && selIdx <= r.end_idx;
      const exactLbl = (r.sym && !r.sym.includes('+')) ? r.sym + ':' : '';
      return `<tr ${isSel?'id="sel-row"':''} class="${isSel?'sel':''} ${r.rel===0?'trig':''}" onclick="selectCycle(${r.idx}, false)">
      <td class="c-muted">${r.rel>=0?'+':''}${r.rel}${r.rel===0?' *':''}</td>
      <td class="c-emu">${r.emu?'E':'N'}</td>
      <td>${r.pc_str}</td>
      <td class="c-sym" style="font-weight:600">${exactLbl}</td>
      <td class="c-muted">${r.bytes}</td>
      <td class="c-op">${r.text}</td>
      <td class="${r.bus_str.includes('W ')?'c-w':'c-r'}">${r.bus_str}</td>
      <td class="c-muted">${r.note}</td>
    </tr>`;
    }).join('');
  } else {
    if (thead) thead.innerHTML = '<tr><th>#Idx</th><th>Rel</th><th>Mode</th><th>Addr24</th><th>Data</th><th>RW</th><th>Type</th><th>Region</th><th>Symbol</th></tr>';
    const rows = DATA.cycles.filter(c => !q ||
      c.addr.toLowerCase().includes(q) || c.region.toLowerCase().includes(q) ||
      c.sym.toLowerCase().includes(q) || c.type.toLowerCase().includes(q)
    ).slice(0, 800);
    tbody.innerHTML = rows.map(c => `<tr ${c.idx===selIdx?'id="sel-row"':''} class="${c.idx===selIdx?'sel':''} ${c.rel===0?'trig':''}" onclick="selectCycle(${c.idx}, false)">
      <td class="c-muted">${c.idx}</td>
      <td class="c-muted">${c.rel>=0?'+':''}${c.rel}</td>
      <td class="c-emu">${c.emu?'E':'N'}</td>
      <td>${c.addr}</td>
      <td>$${c.data.toString(16).toUpperCase().padStart(2,'0')}</td>
      <td class="${c.rw==='W'?'c-w':'c-r'}">${c.rw}</td>
      <td class="c-op">${c.type}</td>
      <td><span class="badge">${c.region}</span></td>
      <td class="c-sym">${c.sym}</td>
    </tr>`).join('');
  }
}

function zoomBy(factor) {
  zoom = Math.max(1, Math.min(120, zoom * factor));
  renderWave(); renderFlame();
}

function zoomReset() {
  zoom = 64;
  renderWave(); renderFlame();
}

function zoomFit() {
  if (!DATA || !DATA.cycles.length) return;
  const W = document.getElementById('wave').clientWidth - 78;
  zoom = Math.max(0.25, Math.min(64, W / DATA.cycles.length));
  startCyc = 0;
  renderWave(); renderFlame();
}

function panBy(frac) {
  if (!DATA || !DATA.cycles.length) return;
  const W = document.getElementById('wave').clientWidth - 78;
  const vis = Math.max(1, W / zoom);
  startCyc = Math.max(0, Math.min(DATA.cycles.length - 1, startCyc + vis * frac));
  renderWave(); renderFlame();
}

function jumpTrigger() {
  if (!DATA) return;
  selectCycle(DATA.trig_idx || 0, true);
}

function selectCycle(idx, scrollTable = true) {
  selIdx = idx;
  startCyc = Math.max(0, idx - 4);
  renderAll();
  if (scrollTable) {
    const row = document.getElementById('sel-row');
    if (row) row.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }
}

function renderInspector() {
  const el = document.getElementById('inspector');
  if (!DATA || !DATA.cycles[selIdx]) return;
  const c = DATA.cycles[selIdx];
  const inst = DATA.instructions.find(i => selIdx >= i.idx && selIdx <= i.end_idx);
  el.innerHTML = `
    <div class="kv">
      <div>Cycle Index</div><div>#${c.idx} (rel ${c.rel>=0?'+':''}${c.rel})</div>
      <div>24-Bit Addr</div><div>$${c.addr} <span class="badge">${c.region}</span></div>
      <div>Data Bus</div><div>$${c.data.toString(16).toUpperCase().padStart(2,'0')} (${c.rw})</div>
      <div>Bus Type</div><div class="c-op">${c.type}</div>
      <div>CPU Mode</div><div class="c-emu">${c.emu ? 'Emulation (E=1)' : 'Native (E=0)'}</div>
      <div>Chip Selects</div><div>/ROM_CS=${c.rom_cs?'0':'1'}  RAM_CS0=${c.ram_cs0?'0':'1'}  /T_CS=${c.t_cs?'0':'1'}</div>
      <div>Symbol</div><div class="c-sym">${c.sym || '(none)'}</div>
      ${inst ? `<div>Instruction</div><div class="c-op">${inst.pc_str}: ${inst.text} ${inst.note}</div>
      <div>Bus Activity</div><div>${inst.bus_str || '(none)'}</div>` : ''}
    </div>
    <div class="c-muted">Loaded symbol maps: ${(DATA.symbols_loaded || []).join(', ')}</div>`;
}

// Canvas interactions (zoom, pan, click)
const waveCv = document.getElementById('wave');
waveCv.addEventListener('wheel', e => {
  e.preventDefault();
  zoom = Math.max(4, Math.min(90, zoom * (e.deltaY < 0 ? 1.2 : 0.84)));
  renderWave(); renderFlame();
});
waveCv.addEventListener('mousedown', e => { dragging = true; dragX = e.clientX; dragStart = startCyc; });
window.addEventListener('mouseup', () => dragging = false);
window.addEventListener('mousemove', e => {
  if (!dragging) return;
  startCyc = Math.max(0, dragStart - (e.clientX - dragX) / zoom);
  renderWave(); renderFlame();
});
waveCv.addEventListener('click', e => {
  if (Math.abs(e.clientX - dragX) > 4) return;
  const idx = Math.floor(startCyc + (e.offsetX - 78) / zoom);
  if (DATA && idx >= 0 && idx < DATA.cycles.length) {
    if (e.shiftKey) { curB = idx; renderWave(); }
    else { selIdx = idx; renderAll(); const row = document.getElementById('sel-row'); if (row) row.scrollIntoView({ block: 'center', behavior: 'smooth' }); }
  }
});


const flameCv = document.getElementById('flame');
flameCv.addEventListener('wheel', e => {
  e.preventDefault();
  zoomBy(e.deltaY < 0 ? 1.2 : 0.84);
});
flameCv.addEventListener('click', e => {
  const idx = Math.floor(startCyc + (e.offsetX - 78) / zoom);
  if (DATA && idx >= 0 && idx < DATA.cycles.length) selectCycle(idx, true);
});
window.addEventListener('keydown', e => {
  if (document.activeElement && (['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName) || document.activeElement.id === 'terminal')) return;
  if (e.key === 'ArrowLeft') { e.preventDefault(); panBy(-0.2); }
  else if (e.key === 'ArrowRight') { e.preventDefault(); panBy(0.2); }
  else if (e.key === '+' || e.key === '=') { zoomBy(1.25); }
  else if (e.key === '-') { zoomBy(0.8); }
});

const termEl = document.getElementById('terminal');
termEl.addEventListener('keydown', e => {
  if (e.metaKey || e.ctrlKey) return;
  e.preventDefault();
  if (e.key === 'Enter') sendTermKey('\r');
  else if (e.key === 'Backspace') sendTermKey('\x08');
  else if (e.key === 'Escape') sendTermKey('\x1b');
  else if (e.key.length === 1) sendTermKey(e.key);
});
fetchTrace();
pollTerm();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        pass

    def _send_json(self, obj: Any, code: int = 200) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            body = HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/trace":
            payload = dict(STATE["decoded"])
            payload["meta"] = STATE["meta"]
            payload["symbols_loaded"] = STATE["symbols"].loaded_sources
            if STATE["sim"] is not None:
                payload["capture_seq"] = STATE["sim"]._capture_seq
            self._send_json(payload)
        elif self.path == "/api/term":
            if STATE["sim"] is None:
                STATE["sim"] = LiveSimSession(REPO_ROOT)
            self._send_json(STATE["sim"].get_status())
        else:
            self.send_error(404)

    def _consume_latest_sim_capture(self) -> Optional[Dict]:
        sim = STATE["sim"]
        if sim is None or sim.latest_capture is None:
            return None
        seq, meta, raw = sim.latest_capture
        if STATE.get("_last_decoded_seq") != seq:
            out_path = REPO_ROOT / "build" / "last_sim.neotrace"
            out_path.parent.mkdir(parents=True, exist_ok=True)
            save_neotrace(out_path, raw, meta)
            _, cycles = load_neotrace(out_path)
            STATE["meta"] = meta
            STATE["decoded"] = decode_trace(cycles, STATE["symbols"], trig_idx=meta.get("trig_idx", 0))
            STATE["_last_decoded_seq"] = seq
        payload = dict(STATE["decoded"])
        payload["meta"] = STATE["meta"]
        payload["symbols_loaded"] = STATE["symbols"].loaded_sources
        payload["capture_seq"] = seq
        return payload

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length", "0"))
        raw_body = self.rfile.read(n).decode("utf-8") if n > 0 else "{}"
        req = json.loads(raw_body or "{}")
        if STATE["sim"] is None:
            STATE["sim"] = LiveSimSession(REPO_ROOT)
        sim: LiveSimSession = STATE["sim"]
        sym_tbl: SymbolTable = STATE["symbols"]

        if self.path == "/api/arm":
            # Toggle disarm if already armed and same button clicked with empty or while armed
            if sim.armed and not req.get("force"):
                st = sim.disarm()
                self._send_json(st)
                return
            trig_str = (req.get("trigger") or "").strip()
            trig_addr = sym_tbl.lookup(trig_str) if trig_str else None
            if trig_str and trig_addr is None:
                self._send_json({"error": f"Unknown trigger symbol/address: {trig_str}"}, code=400)
                return
            samples = max(64, min(32768, int(req.get("samples", 2048))))
            prev_seq = sim._capture_seq
            st = sim.arm_live(
                max_samples=samples,
                pre_samples=min(128, samples // 8),
                trigger_addr=trig_addr,
                trigger_type=req.get("trigger_type", "ANY"),
                label=trig_str or "IMMEDIATE",
            )
            if sim._capture_seq > prev_seq:
                st["captured"] = self._consume_latest_sim_capture()
            self._send_json(st)

        elif self.path == "/api/sim_capture":
            trig_str = (req.get("trigger") or "").strip()
            trig_addr = sym_tbl.lookup(trig_str) if trig_str else None
            if trig_str and trig_addr is None:
                self._send_json({"error": f"Unknown trigger symbol/address: {trig_str}"}, code=400)
                return
            samples = max(64, min(32768, int(req.get("samples", 2048))))
            sim.capture(
                max_samples=samples,
                pre_samples=min(128, samples // 8),
                trigger_addr=trig_addr,
                trigger_type=req.get("trigger_type", "ANY"),
                send_cmd=req.get("cmd") or None,
                reset_first=bool(req.get("reset", True)),
                label=trig_str,
            )
            payload = self._consume_latest_sim_capture()
            self._send_json(payload)

        elif self.path == "/api/term/send":
            prev_seq = sim._capture_seq
            st = sim.send_keys(req.get("text", ""))
            if sim._capture_seq > prev_seq:
                self._consume_latest_sim_capture()
            self._send_json(st)

        elif self.path == "/api/term/reset":
            txt = sim.reset_machine()
            self._send_json({"text": txt, "armed": sim.armed, "capture_seq": sim._capture_seq})

        else:
            self.send_error(404)


def main() -> None:
    ap = argparse.ArgumentParser(description="AIM-65 NEO Web Logic Analyzer & 65C816 Bus Decoder")
    ap.add_argument("--trace", type=str, default="build/sample_boot.neotrace", help="Initial .neotrace file")
    ap.add_argument("--port", type=int, default=8765, help="Local HTTP port")
    args = ap.parse_args()

    trace_path = Path(args.trace)
    if not trace_path.is_file():
        meta, raw = capture_from_simulator(REPO_ROOT, max_samples=2048)
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        save_neotrace(trace_path, raw, meta)

    meta, cycles = load_neotrace(trace_path)
    STATE["meta"] = meta
    STATE["decoded"] = decode_trace(cycles, STATE["symbols"], trig_idx=meta.get("trig_idx", 0))
    STATE["sim"] = LiveSimSession(REPO_ROOT)

    url = f"http://127.0.0.1:{args.port}"
    print(f"[AIM-65 NEO Logic Analyzer] Serving on {url} (symbols: {len(STATE['symbols'].name_to_addr)})")
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
