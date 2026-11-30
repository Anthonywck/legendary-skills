#!/usr/bin/env node
'use strict';

/**
 * Markdown → 飞书块 JSON。
 *
 * 用法:
 *   node md2blocks.js <in.md> <out.json> [--offset <n>]
 *
 * 输出可直接喂给 lark-wiki.js 的 insert --json：
 *   [{ block_id, block_type, ... }, ...]
 *
 * 支持:
 *   # H1          → 跳过（正文不重复文档标题）
 *   ## / ###      → heading2 / heading3
 *   - 项          → bullet（4 空格缩进为子块）
 *   1. 项         → ordered
 *   > 引用        → quote_container
 *   ```lang       → code（语言按飞书枚举映射）
 *   | 表格 |      → table
 *   ---           → divider
 *   $...$         → 行内 equation
 *   $$...$$       → 独占段落 equation
 *   **加粗**      → 独立 text_run，带 bold
 *   `代码`        → 独立 text_run，带 inline_code
 *
 * block_id 用 b0..bn 顺序生成，同一份输入产出稳定。
 */

const fs = require('fs');

/* ---------- 飞书块类型 ---------- */
const BT = {
  TEXT: 2, H1: 3, H2: 4, H3: 5,
  BULLET: 12, ORDERED: 13, CODE: 14,
  QUOTE: 34, DIVIDER: 22, TABLE: 31,
};

/* ---------- 代码块语言枚举（飞书 1–75） ---------- */
const LANG = {
  bash: 7, sh: 7, shell: 7, zsh: 7, powershell: 46, ps1: 46,
  python: 49, py: 49, javascript: 30, js: 30, typescript: 63, ts: 63,
  json: 28, yaml: 67, yml: 67, xml: 66, html: 24, css: 12,
  sql: 56, c: 10, cpp: 9, java: 29, go: 22, rust: 53,
  makefile: 38, cmake: 68, diff: 69, toml: 75, markdown: 39, md: 39,
  latex: 33, tex: 33,
  // 飞书枚举中不存在 → 不标注
  verilog: null, systemverilog: null, sv: null, vhdl: null,
  tcl: null, sdc: null, wavedrom: null, mermaid: null, text: null,
};

/* ---------- 行内元素解析 ---------- */

/** 把一行文本拆成飞书 elements（支持 **粗体**、`行内代码`、$公式$）。 */
function parseInline(text) {
  const els = [];
  const push = (run) => {
    if (!run.content) return;
    els.push({ text_run: run });
  };

  // 依次匹配 **bold** / `code` / $公式$ / 普通文本
  const re = /(\*\*([^*]+)\*\*)|(`([^`]+)`)|(\$([^$]+)\$)/g;
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) push({ content: text.slice(last, m.index) });

    if (m[2] !== undefined) {
      push({ content: m[2], text_element_style: { bold: true } });
    } else if (m[4] !== undefined) {
      push({ content: m[4], text_element_style: { inline_code: true } });
    } else if (m[6] !== undefined) {
      // 行内公式
      els.push({ equation: { content: m[6].trim(), text_element_style: {} } });
    }
    last = re.lastIndex;
  }
  if (last < text.length) push({ content: text.slice(last) });

  if (els.length === 0) push({ content: '' });
  return els;
}

/* ---------- 块构造 ---------- */

let seq = 0;
const nextId = () => `b${seq++}`;

/** 当前打开的列表层级，用于把缩进子项挂到正确的父块上。 */
const listStack = [];

function mkText(text, style) {
  return { block_id: nextId(), block_type: BT.TEXT, text: { elements: parseInline(text), style: style || {} } };
}

function mkHeading(level, text) {
  const t = level === 2 ? BT.H2 : BT.H3;
  const key = level === 2 ? 'heading2' : 'heading3';
  return { block_id: nextId(), block_type: t, [key]: { elements: parseInline(text) } };
}

function mkBullet(text) {
  return { block_id: nextId(), block_type: BT.BULLET, bullet: { elements: parseInline(text) } };
}

function mkOrdered(text) {
  return { block_id: nextId(), block_type: BT.ORDERED, ordered: { elements: parseInline(text) } };
}

function mkCode(lang, code) {
  const langNum = LANG[(lang || '').toLowerCase()];
  const style = langNum ? { language: langNum } : {};
  return {
    block_id: nextId(), block_type: BT.CODE,
    code: { elements: [{ text_run: { content: code } }], style },
  };
}

function mkQuote(text) {
  // 引用容器 + 一个文本子块。嵌套只靠 children，不写 parent_id。
  const pid = nextId(), cid = nextId();
  return [
    { block_id: pid, block_type: BT.QUOTE, quote_container: {}, children: [cid] },
    { block_id: cid, block_type: BT.TEXT, text: { elements: parseInline(text), style: {} } },
  ];
}

function mkDivider() {
  return { block_id: nextId(), block_type: BT.DIVIDER, divider: {} };
}

function mkEquationBlock(content) {
  return {
    block_id: nextId(), block_type: BT.TEXT,
    text: { elements: [{ equation: { content: content.trim(), text_element_style: {} } }], style: {} },
  };
}

/**
 * 表格：table 块 + N 个 table_cell 块 + 每格一个 text 块。
 * 返回全部块（含 descendants）。
 */
function mkTable(rows) {
  const cols = Math.max(...rows.map((r) => r.length));
  const norm = rows.map((r) => {
    const c = r.slice();
    while (c.length < cols) c.push('');
    return c;
  });

  const tableId = nextId();
  const cellIds = [];
  const all = [];

  all.push({
    block_id: tableId, block_type: BT.TABLE,
    table: { property: { row_size: norm.length, column_size: cols, header_row: true } },
  });

  norm.forEach((row, r) => {
    row.forEach((cell, c) => {
      const cellId = nextId();
      const textId = nextId();
      cellIds.push(cellId);
      // 表头加粗
      const els = parseInline(cell);
      if (r === 0) {
        els.forEach((e) => {
          if (e.text_run) {
            e.text_run.text_element_style = { ...(e.text_run.text_element_style || {}), bold: true };
          }
        });
      }
      all.push({ block_id: cellId, block_type: 32, table_cell: {}, children: [textId] });
      all.push({ block_id: textId, block_type: BT.TEXT, text: { elements: els, style: {} } });
    });
  });

  all[0].children = cellIds;
  return all;
}

/* ---------- 主解析 ---------- */

function splitTableRow(line) {
  let s = line.trim();
  if (s.startsWith('|')) s = s.slice(1);
  if (s.endsWith('|')) s = s.slice(0, -1);
  return s.split('|').map((c) => c.trim());
}

const SEP_RE = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$/;

function convert(md) {
  const lines = md.split(/\r?\n/);
  const blocks = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    // 空行
    if (!trimmed) { i++; continue; }

    // 代码块
    if (trimmed.startsWith('```')) {
      const lang = trimmed.slice(3).trim();
      const buf = [];
      i++;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        buf.push(lines[i]);
        i++;
      }
      i++; // 跳过结束围栏
      blocks.push(mkCode(lang, buf.join('\n')));
      continue;
    }

    // 块级公式
    if (trimmed.startsWith('$$') && trimmed.endsWith('$$') && trimmed.length > 4) {
      blocks.push(mkEquationBlock(trimmed.slice(2, -2)));
      i++;
      continue;
    }

    // 分割线
    if (/^-{3,}$/.test(trimmed)) {
      blocks.push(mkDivider());
      i++;
      continue;
    }

    // 表格
    if (trimmed.startsWith('|') && i + 1 < lines.length && SEP_RE.test(lines[i + 1])) {
      const rows = [splitTableRow(trimmed)];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        rows.push(splitTableRow(lines[i].trim()));
        i++;
      }
      blocks.push(...mkTable(rows));
      continue;
    }

    // 标题
    let m = /^(#{1,3})\s+(.*)$/.exec(trimmed);
    if (m) {
      const lv = m[1].length;
      if (lv === 1) { i++; continue; }   // H1 跳过
      blocks.push(mkHeading(lv, m[2]));
      i++;
      continue;
    }

    // 引用
    if (trimmed.startsWith('>')) {
      const buf = [];
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        buf.push(lines[i].trim().replace(/^>\s?/, ''));
        i++;
      }
      blocks.push(...mkQuote(buf.join(' ')));
      continue;
    }

    // 无序列表（缩进 ≥2 空格为子项，靠 children 挂载）
    m = /^(\s*)[-*+]\s+(.*)$/.exec(line);
    if (m) {
      pushListItem(blocks, mkBullet, m[2], m[1].length);
      i++;
      continue;
    }

    // 有序列表
    m = /^(\s*)\d+[.)]\s+(.*)$/.exec(line);
    if (m) {
      pushListItem(blocks, mkOrdered, m[2], m[1].length);
      i++;
      continue;
    }

    // 普通段落
    blocks.push(mkText(trimmed));
    listStack.length = 0;
    i++;
  }

  return blocks;
}

/**
 * 列表项入栈。缩进更大的项挂到最近的、缩进更小的同族兄弟下。
 * 嵌套关系只能写 children——写 parent_id 会报 open schema mismatch。
 */
function pushListItem(blocks, make, text, indent) {
  while (listStack.length && listStack[listStack.length - 1].indent >= indent) {
    listStack.pop();
  }
  const b = make(text);
  const parent = listStack[listStack.length - 1];
  if (parent) {
    const pb = blocks.find((x) => x.block_id === parent.id);
    if (pb) (pb.children = pb.children || []).push(b.block_id);
  }
  blocks.push(b);
  listStack.push({ indent, id: b.block_id });
}

/* ---------- 入口 ---------- */

const [SRC, OUT] = process.argv.slice(2);
if (!SRC || !OUT) {
  console.error('用法: node md2blocks.js <in.md> <out.json>');
  process.exit(2);
}

const md = fs.readFileSync(SRC, 'utf8');
const blocks = convert(md);

// 顶层块：没有被任何其他块 children 引用的块
const referenced = new Set();
for (const b of blocks) {
  (b.children || []).forEach((c) => referenced.add(c));
}
const topLevel = blocks.filter((b) => !referenced.has(b.block_id)).map((b) => b.block_id);

const stat = {};
for (const b of blocks) stat[b.block_type] = (stat[b.block_type] || 0) + 1;

fs.writeFileSync(OUT, JSON.stringify({ children_id: topLevel, descendants: blocks }, null, 2), 'utf8');
console.error(`顶层=${topLevel.length} 总计=${blocks.length} 按类型=${JSON.stringify(stat)}`);
