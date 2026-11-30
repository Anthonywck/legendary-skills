#!/usr/bin/env node
'use strict';

/**
 * 飞书知识库写入工具。
 *
 * 用法:
 *   node lark-wiki.js node-create --space <space_id> --parent <node_token> --title "<标题>" [--type docx]
 *   node lark-wiki.js node-move   --space <space_id> --node <node_token> --parent <node_token>
 *   node lark-wiki.js node-title  --space <space_id> --node <node_token> --title "<新标题>"
 *   node lark-wiki.js node-list   --space <space_id> [--parent <node_token>]
 *   node lark-wiki.js node-info   --token <node_token>
 *
 *   node lark-wiki.js blocks      --doc <doc_token>             列出顶层块
 *   node lark-wiki.js blocks      --doc <doc_token> --tree      递归列出
 *   node lark-wiki.js get         --doc <doc_token> --block <block_id>
 *   node lark-wiki.js insert      --doc <doc_token> --index <n> --json <file>
 *   node lark-wiki.js delete      --doc <doc_token> --index <n> [--count <m>]
 *   node lark-wiki.js text        --doc <doc_token> --block <id> --text "<新内容>"
 *   node lark-wiki.js mermaid     --doc <doc_token> --index <n> --code-file <f.mmd>
 *
 * 凭据从环境变量读（LARK_APP_ID / LARK_APP_SECRET）；
 * 用 lark.sh 包装可从 MCP 配置自动取，不落盘。
 *
 * 所有写操作只用到 lark-board-bridge 同目录的 node_modules，
 * 不额外引入依赖。
 */

const fs = require('fs');
const path = require('path');

function req(rel) {
  // 依赖解析顺序：
  //   1. 环境变量 LARK_SDK_DIR 指向的 node_modules
  //   2. 当前脚本目录的 node_modules
  //   3. lark-board-bridge（同级 workspace 下的工具目录）
  //   4. 从脚本目录逐级向上找 node_modules
  const roots = [];
  if (process.env.LARK_SDK_DIR) roots.push(path.join(process.env.LARK_SDK_DIR, 'node_modules'));
  roots.push(path.join(__dirname, 'node_modules'));
  roots.push(path.join(__dirname, '..', 'node_modules'));

  // 从脚本目录向上最多找 5 级，探测 lark-board-bridge
  let p = __dirname;
  for (let i = 0; i < 5; i++) {
    roots.push(path.join(p, 'lark-board-bridge', 'node_modules'));
    const up = path.dirname(p);
    if (up === p) break;
    p = up;
  }

  for (const r of roots) {
    try { return require(path.join(r, rel)); } catch (_) { /* 继续尝试 */ }
  }
  throw new Error(
    `找不到依赖 ${rel}。\n` +
    '处理方式：设置环境变量 LARK_SDK_DIR 指向装有该依赖的目录，\n' +
    '或在该目录执行 npm i @larksuiteoapi/node-sdk。\n' +
    `已尝试：\n  ${roots.join('\n  ')}`,
  );
}

const lark = req('@larksuiteoapi/node-sdk');

const appId = process.env.LARK_APP_ID;
const appSecret = process.env.LARK_APP_SECRET;
if (!appId || !appSecret) {
  console.error('缺少 LARK_APP_ID / LARK_APP_SECRET。请用 ./lark.sh 调用，或先导出环境变量。');
  process.exit(2);
}

const client = new lark.Client({
  appId,
  appSecret,
  loggerLevel: lark.LoggerLevel.error,
  domain: process.env.LARK_DOMAIN || undefined,
});

// ---------------------------------------------------------------- 工具函数

function parseArgs(argv) {
  const out = { _: [] };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    if (a.startsWith('--')) {
      const k = a.slice(2);
      const next = argv[i + 1];
      if (next === undefined || next.startsWith('--')) out[k] = true;
      else { out[k] = next; i++; }
    } else out._.push(a);
  }
  return out;
}

function unwrap(res, label) {
  if (!res) throw new Error(`${label}: 空响应`);
  if (res.code !== undefined && res.code !== 0) {
    throw new Error(`${label}: code=${res.code} msg=${res.msg}`);
  }
  return res.data !== undefined ? res.data : res;
}

function out(obj) {
  console.log(JSON.stringify(obj, null, 2));
}

/** 指数退避重试；飞书限频 3 次/秒，429 / 99991400 时重试。 */
async function retry(fn, label, max = 5) {
  let delay = 400;
  for (let i = 0; ; i++) {
    try {
      return await fn();
    } catch (e) {
      const code = e && (e.code || (e.response && e.response.data && e.response.data.code));
      const retriable = code === 429 || code === 99991400 || (e.response && e.response.status === 429);
      if (!retriable || i >= max) throw new Error(`${label}: ${e.message}`);
      await new Promise((r) => setTimeout(r, delay));
      delay *= 2;
    }
  }
}

const reqOpts = () => ({ headers: { 'Content-Type': 'application/json; charset=utf-8' } });

// ---------------------------------------------------------------- wiki 节点

async function cmdNodeCreate(argv) {
  if (!argv.space || !argv.parent || !argv.title) {
    throw new Error('用法: node-create --space <space_id> --parent <node_token> --title "<标题>" [--type docx]');
  }
  const data = {
    obj_type: argv.type || 'docx',
    parent_node_token: argv.parent,
    node_type: 'origin',
    title: String(argv.title),
  };
  const res = await retry(() => client.wiki.v2.spaceNode.create(
    { path: { space_id: argv.space }, data }, reqOpts(),
  ), 'node-create');
  const d = unwrap(res, 'node-create');
  const node = d.node || {};
  out({
    ok: true,
    node_token: node.node_token,
    obj_token: node.obj_token,
    obj_type: node.obj_type,
    title: node.title,
    parent_node_token: node.parent_node_token,
  });
}

async function cmdNodeMove(argv) {
  if (!argv.space || !argv.node || !argv.parent) {
    throw new Error('用法: node-move --space <space_id> --node <node_token> --parent <node_token>');
  }
  const res = await retry(() => client.wiki.v2.spaceNode.move({
    path: { space_id: argv.space, node_token: argv.node },
    data: { target_parent_token: argv.parent, target_space_id: argv['target-space'] || argv.space },
  }, reqOpts()), 'node-move');
  out({ ok: true, data: unwrap(res, 'node-move') });
}

async function cmdNodeTitle(argv) {
  if (!argv.space || !argv.node || !argv.title) {
    throw new Error('用法: node-title --space <space_id> --node <node_token> --title "<新标题>"');
  }
  const res = await retry(() => client.wiki.v2.spaceNode.updateTitle({
    path: { space_id: argv.space, node_token: argv.node },
    data: { title: String(argv.title) },
  }, reqOpts()), 'node-title');
  out({ ok: true, data: unwrap(res, 'node-title') });
}

async function cmdNodeList(argv) {
  if (!argv.space) throw new Error('用法: node-list --space <space_id> [--parent <node_token>]');
  const params = { page_size: 50 };
  if (argv.parent) params.parent_node_token = argv.parent;
  const res = await retry(() => client.wiki.v2.spaceNode.list({
    path: { space_id: argv.space }, params,
  }, reqOpts()), 'node-list');
  const d = unwrap(res, 'node-list');
  const items = (d.items || []).map((n) => ({
    node_token: n.node_token,
    obj_token: n.obj_token,
    obj_type: n.obj_type,
    title: n.title,
    has_child: n.has_child,
    parent_node_token: n.parent_node_token,
  }));
  out({ count: items.length, items });
}

async function cmdNodeInfo(argv) {
  if (!argv.token) throw new Error('用法: node-info --token <node_token>');
  const res = await retry(() => client.wiki.v2.space.getNode({
    params: { token: argv.token },
  }, reqOpts()), 'node-info');
  out({ ok: true, node: unwrap(res, 'node-info').node });
}

// ---------------------------------------------------------------- 文档块

async function cmdBlocks(argv) {
  if (!argv.doc) throw new Error('用法: blocks --doc <doc_token> [--block <id>] [--tree]');
  const parent = argv.block || argv.doc;
  const res = await retry(() => client.docx.v1.documentBlockChildren.get({
    path: { document_id: argv.doc, block_id: parent },
    params: { page_size: 500, document_revision_id: -1 },
  }, reqOpts()), 'blocks');
  const d = unwrap(res, 'blocks');
  const rows = (d.items || []).map((b, i) => summarizeBlock(b, i));
  if (!argv.tree) return out({ parent, count: rows.length, blocks: rows });

  // 递归展开
  const full = [];
  for (const r of rows) {
    full.push(r);
    if (r.has_child) {
      const kids = await cmdBlocksTree(argv.doc, r.block_id);
      for (const k of kids) full.push({ ...k, depth: (k.depth || 0) + 1 });
    }
  }
  out({ parent, count: full.length, blocks: full });
}

async function cmdBlocksTree(doc, blockId, depth = 0) {
  const res = await retry(() => client.docx.v1.documentBlockChildren.get({
    path: { document_id: doc, block_id: blockId },
    params: { page_size: 500, document_revision_id: -1 },
  }, reqOpts()), 'blocks.tree');
  const d = unwrap(res, 'blocks.tree');
  const acc = [];
  for (let i = 0; i < (d.items || []).length; i++) {
    const b = d.items[i];
    const s = { ...summarizeBlock(b, i), depth };
    acc.push(s);
    if (b.children && b.children.length) {
      acc.push(...await cmdBlocksTree(doc, b.block_id, depth + 1));
    }
  }
  return acc;
}

function summarizeBlock(b, index) {
  const type = b.block_type;
  const o = { index, block_id: b.block_id, block_type: type, has_child: !!b.has_child };
  if (b.text) o.text = elementsText(b.text.elements);
  if (b.heading1) o.text = elementsText(b.heading1.elements);
  if (b.heading2) o.text = elementsText(b.heading2.elements);
  if (b.heading3) o.text = elementsText(b.heading3.elements);
  if (b.code) o.code = elementsText(b.code.elements).slice(0, 120);
  if (b.board) o.board = b.board.token || b.board.whiteboard_id;
  if (b.equation) o.equation = b.equation.content;
  return o;
}

function elementsText(els) {
  if (!els) return '';
  return els.map((e) => {
    if (e.text_run) return e.text_run.content || '';
    if (e.equation) return `$${e.equation.content || ''}$`;
    return '';
  }).join('');
}

async function cmdGetCli(argv) {
  if (!argv.doc || !argv.block) throw new Error('用法: get --doc <doc_token> --block <block_id>');
  const res = await retry(() => client.docx.v1.documentBlock.get({
    path: { document_id: argv.doc, block_id: argv.block },
    params: { document_revision_id: -1 },
  }, reqOpts()), 'get');
  out(unwrap(res, 'get'));
}

async function cmdInsert(argv) {
  if (!argv.doc || argv.index === undefined || !argv.json) {
    throw new Error('用法: insert --doc <doc_token> --index <n> --json <file>');
  }
  const raw = JSON.parse(fs.readFileSync(argv.json, 'utf8'));

  // 两种输入形态：
  //   A. { children_id: [...], descendants: [...] }  完整 spec（推荐，表格/嵌套块必须用）
  //   B. [ {...}, {...} ]                            扁平数组，顶层块 = 全部元素
  let childrenId, descendants;
  if (Array.isArray(raw)) {
    descendants = raw;
    childrenId = raw.filter((b) => !b.parent_id).map((b) => b.block_id);
  } else {
    descendants = raw.descendants || [];
    childrenId = raw.children_id || descendants.filter((b) => !b.parent_id).map((b) => b.block_id);
  }
  if (!descendants.length) throw new Error('insert: descendants 为空');
  if (!childrenId.length) throw new Error('insert: children_id 为空');

  const res = await retry(() => client.docx.v1.documentBlockDescendant.create({
    path: { document_id: argv.doc, block_id: argv.block || argv.doc },
    params: { document_revision_id: -1 },
    data: { index: Number(argv.index), children_id: childrenId, descendants },
  }, reqOpts()), 'insert');
  out({ ok: true, index: Number(argv.index), topLevel: childrenId.length, total: descendants.length,
        data: unwrap(res, 'insert') });
}

async function cmdDelete(argv) {
  if (!argv.doc || argv.index === undefined) {
    throw new Error('用法: delete --doc <doc_token> [--block <parent>] --index <n> [--count <m>]');
  }
  const start = Number(argv.index);
  const count = Number(argv.count || 1);
  const res = await retry(() => client.docx.v1.documentBlockChildren.batchDelete({
    path: { document_id: argv.doc, block_id: argv.block || argv.doc },
    params: { document_revision_id: -1 },
    data: { start_index: start, end_index: start + count },
  }, reqOpts()), 'delete');
  out({ ok: true, start, count, data: unwrap(res, 'delete') });
}

async function cmdText(argv) {
  if (!argv.doc || !argv.block || argv.text === undefined) {
    throw new Error('用法: text --doc <doc_token> --block <id> --text "<新内容>"');
  }
  const res = await retry(() => client.docx.v1.documentBlock.patch({
    path: { document_id: argv.doc, block_id: argv.block },
    params: { document_revision_id: -1 },
    data: { update_text_elements: { elements: [{ text_run: { content: String(argv.text) } }] } },
  }, reqOpts()), 'text');
  out({ ok: true, data: unwrap(res, 'text') });
}

// ---------------------------------------------------------------- Mermaid

async function cmdMermaid(argv) {
  if (!argv.doc || argv.index === undefined || !argv['code-file']) {
    throw new Error('用法: mermaid --doc <doc_token> --index <n> --code-file <f.mmd>');
  }
  const docToken = argv.doc;
  const index = Number(argv.index);
  const code = fs.readFileSync(argv['code-file'], 'utf8');

  // 1) 插入空画板块（block_type=43）
  const ins = await retry(() => client.docx.v1.documentBlockDescendant.create({
    path: { document_id: docToken, block_id: docToken },
    params: { document_revision_id: -1 },
    data: {
      index,
      children_id: ['board_tmp'],
      descendants: [{ block_id: 'board_tmp', block_type: 43, board: { align: 1 } }],
    },
  }, reqOpts()), 'insertBoard');
  const boardBlock = (unwrap(ins, 'insertBoard').children || [])[0];
  const whiteboardId = boardBlock && boardBlock.board
    && (boardBlock.board.token || boardBlock.board.whiteboard_id);

  const rollback = async (why) => {
    await retry(() => client.docx.v1.documentBlockChildren.batchDelete({
      path: { document_id: docToken, block_id: docToken },
      params: { document_revision_id: -1 },
      data: { start_index: index, end_index: index + 1 },
    }, reqOpts()), 'rollback').catch((e) => console.error(`[ROLLBACK FAILED ${index}] ${e.message}`));
    throw new Error(why);
  };

  if (!whiteboardId) {
    await rollback('画板块未返回 whiteboard token: ' + JSON.stringify(boardBlock));
  }

  // 2) 依次尝试 syntax_type 2(Mermaid) → 1 → 0
  const attempts = [];
  for (const st of [2, 1, 0]) {
    try {
      const p = await retry(() => client.board.v1.whiteboardNode.createPlantuml({
        path: { whiteboard_id: whiteboardId },
        data: { plant_uml_code: code, syntax_type: st, parse_mode: 1, overwrite: true },
      }, reqOpts()), `plantuml(${st})`);
      const pd = unwrap(p, `plantuml(${st})`);

      // 3) 校验节点数 > 0
      const l = await retry(() => client.board.v1.whiteboardNode.list({
        path: { whiteboard_id: whiteboardId },
      }, reqOpts()), 'nodeList');
      const nodes = (unwrap(l, 'nodeList') || {}).nodes || [];
      if (nodes.length > 0) {
        return out({
          ok: true, level: 'board', index, boardBlockId: boardBlock.block_id,
          whiteboardId, syntaxType: st, nodeId: pd && pd.node_id, nodeCount: nodes.length,
        });
      }
      attempts.push(`syntax_type=${st}: 解析成功但无节点`);
    } catch (e) {
      attempts.push(`syntax_type=${st}: ${e.message}`);
    }
  }

  // 4) 全部失败 → 回滚，原代码块保留
  await rollback('画板转换失败，已回滚：' + attempts.join(' | '));
}

// ---------------------------------------------------------------- 入口

const argv = parseArgs(process.argv.slice(2));
const cmd = argv._[0];

const table = {
  'node-create': cmdNodeCreate,
  'node-move': cmdNodeMove,
  'node-title': cmdNodeTitle,
  'node-list': cmdNodeList,
  'node-info': cmdNodeInfo,
  blocks: cmdBlocks,
  get: cmdGetCli,
  insert: cmdInsert,
  delete: cmdDelete,
  text: cmdText,
  mermaid: cmdMermaid,
};

if (!cmd || !table[cmd]) {
  console.error('可用命令: ' + Object.keys(table).join(' / '));
  process.exit(2);
}

table[cmd](argv).catch((e) => {
  console.error('[ERROR] ' + e.message);
  process.exit(1);
});
