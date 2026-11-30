# 落库：从 Markdown 到飞书

## 两条路径

| 路径 | 能力 | 何时用 |
| --- | --- | --- |
| **A. MCP 原生**（`docx_builtin_import`） | 只能新建到「我的空间」，**挂不进 wiki** | 环境里没有桥接工具时的降级 |
| **B. 桥接工具**（`scripts/lark-wiki.js`） | 建节点 + 写块 + 挂载，**完整闭环** | 有 node-sdk 依赖时的首选 |

**先探 B，不行再降 A。** B 能跑就别用 A——A 会留下需要手动拖动的位置问题。

## 探环境

```bash
node scripts/lark-wiki.js          # 能列出命令 = 依赖 OK
./lark.sh node-list --space <id>   # 能返回 = 凭据 OK
```

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `找不到依赖 @larksuiteoapi/node-sdk` | 未装 SDK 或路径不对 | 设 `LARK_SDK_DIR`，或在工具目录 `npm i @larksuiteoapi/node-sdk` |
| `缺少 LARK_APP_ID / LARK_APP_SECRET` | 直接跑了 `.js` 没走 `.sh` | 改用 `./lark.sh`，或导出这两个环境变量 |
| `未能从 claude mcp 配置读取凭据` | MCP 未配置或名字不是 `lark-mcp` | 显式导出环境变量 |

凭据只从环境变量读，不回显、不落盘。`lark.sh` 通过 `claude mcp get lark-mcp` 取值后直接传给子进程。

## 路径 B：完整落库

### 步骤

```
1. node-create   在父节点下建空文档节点，拿 obj_token
2. md → blocks   把 Markdown 转成飞书块 JSON
3. insert        按 index 写入块
4. 排版校验      blocks --tree 核对块数与结构
5. 回填 node     把 node_token 写回 catalog
```

### 建节点

```bash
./lark.sh node-create \
  --space  <space_id> \
  --parent <父节点 node_token> \
  --title  "<文档标题>"
```

返回 `node_token`（wiki 节点）与 `obj_token`（文档本体）。**写块用 `obj_token`**，
回填 catalog 与生成链接用 `node_token`。

参数来自飞书 `wiki/v2/spaces/:space_id/nodes` 接口，`obj_type` 取 `docx`。
标题必须是完整中文标题，不要用文件名 slug。

### 写块

**用 `md2blocks.js` 从 Markdown 直接生成，不要手写块 JSON。**

```bash
node scripts/md2blocks.js 正文.md blocks.json      # Markdown → 块
./scripts/lark.sh insert --doc <obj_token> --index 0 --json blocks.json
```

`index` 从 0 开始；连续插入时每次都要重新取当前块数，不要复用旧 index。

### 块 JSON 的三种形态（实测）

| 形态 | 结构 |
| --- | --- |
| 纯文本块 | `{ block_id, block_type: 2, text: { elements: [...], style: {} } }` |
| 嵌套块（如引用） | 父块带 `children: [子块id]`，**子块不写 `parent_id`** |
| 表格 | 见下 |

### 三条实测踩过的坑

**① 嵌套关系只能用 `children`，不能用 `parent_id`。**
写 `parent_id` 会报 `open schema mismatch`。
顶层块由 insert 的 `children_id` 数组指定，不由 `children` 推导。

**② 表格必须用 `children` 挂单元格，不能只写 `table.cells`。**

```json
[
  { "block_id": "tbl", "block_type": 31, "children": ["c0","c1","c2","c3"],
    "table": { "property": { "row_size": 2, "column_size": 2, "header_row": true } } },
  { "block_id": "c0", "block_type": 32, "table_cell": {}, "children": ["t0"] },
  { "block_id": "t0", "block_type": 2,
    "text": { "elements": [{ "text_run": { "content": "表头", "text_element_style": { "bold": true } } }], "style": {} } }
]
```

单元格按**行优先**顺序排列，数量必须等于 `row_size × column_size`。
表头加粗要写进 `text_element_style.bold`，不是 `**`。

**③ `text` / `code` 等块要显式带 `style: {}`。**
缺 `style` 在部分块型上会触发 schema 校验失败。

### insert 的输入格式

```json
{ "children_id": ["顶层块1", "顶层块2"], "descendants": [ 全部块（含嵌套） ] }
```

扁平数组 `[块1, 块2]` 也是合法输入，此时全部元素都视为顶层块——
**只适用于没有嵌套的简单文档**。`md2blocks.js` 输出的是第一种。

### 常用块类型

| `block_type` | 含义 |
| --- | --- |
| 2 | 文本段落 |
| 3 / 4 / 5 | H1 / H2 / H3 |
| 12 | 项目符号列表 |
| 13 | 有序列表 |
| 14 | 代码块 |
| 31 | 表格 |
| 34 | 引用容器 |
| 43 | 画板 |

> 块类型编号以飞书 openapi 文档为准；上表是实测可用的子集。

### 公式

飞书把公式存在元素的 `equation` 字段里，**不是** `text_run`：

```json
{ "equation": { "content": "T_a \\gg T_b", "text_element_style": {} } }
```

| 源写法 | 写入形态 |
| --- | --- |
| `$$...$$` 独占一段 | 段落块，`elements` 中只有一个 `equation` |
| `$...$` 出现在句中 | 段落 `elements` 里夹一个 `equation`，前后是 `text_run` |
| 表格单元格内 `$...$` | 该单元格段落内嵌 `equation` |
| 代码块里的 `$` | **不动** |
| 转义 `\$` | **不动**，保持字面 |

`content` 只放公式本体，**不含 `$` / `$$` 定界符**。

写入后必须扫三种残留，任一出现即视为未完成：

1. 文本里能搜到裸 `$$`
2. 文本里出现 `$...$` 形式
3. `equation.content` 为空字符串

失败处理：保留该处原始文本（含 `$`），列入报告。不得删公式、不得用图片或 Unicode 上下标伪造。

### 交叉引用

顺序不能乱：

```
1. 先建完全部节点，拿到所有 node_token
2. 建立 .md 路径 → node_token 映射
3. 替换正文里的相对链接，重新生成块 JSON
4. 再插入
```

边建边替换会留下一批指向 `TBD` 的链接。

未在映射表内的链接（目录页、外部资料）保留原样并列入报告。

## Mermaid 转画板

### 硬约束

飞书 **MCP 没有暴露画板写入接口**，只有只读的 `board.v1.whiteboardNode.list`。
必须用 node-sdk 调 API。`scripts/lark-wiki.js` 的 `mermaid` 子命令已经封装好。

### 三步链

```
1. 插入 block_type=43 的空画板块
2. 取返回的 board.token 作为 whiteboard_id
3. createPlantuml(syntax_type=2 → 1 → 0 依次尝试)
4. whiteboardNode.list 校验 nodes.length > 0
5. 全部失败 → 回滚删除空画板块，原代码块不动
```

```bash
./lark.sh mermaid --doc <obj_token> --index <n> --code-file <图.mmd>
```

### 铁律

- **禁止「代码块被删但画板没插上」**。删代码块前必须确认 `nodeCount > 0`。
- 画板插入后，原代码块的 index 会 +1。删除时用新 index。
- 不得改动 Mermaid 源码的节点、连线、文字与语法。
- 逐图处理，一张核验通过再动下一张。
- 飞书文档接口限频 3 次/秒；遇 `429` / `99991400` 用指数退避（起始 400ms，翻倍）。

### 不适用：WaveDrom

` ```wavedrom ` 不是 Mermaid，PlantUML 解析器无法识别。

- **不尝试转换**，原样保留代码块，一个字符都不动。
- 报告中单列一行说明「WaveDrom 不适用画板转换，已保留原代码块」。

## 路径 A：降级方案

```bash
docx_builtin_import(file_name=<标题>, markdown=<正文>)
```

| 参数 | 约束 |
| --- | --- |
| `file_name` | ≤27 字符，超长按「主体 + 动作」截断 |
| `markdown` | 无 frontmatter、无 H1；≤20 MB |

**这个接口没有 `parent_token` 参数**，文档固定落在「我的空间」根目录。
必须如实告诉用户：

```
已导入：{标题}
  目标位置：{空间} / {节点}
  链接：{url}

⚠️ 当前环境无法直接挂到「{节点}」，需在飞书里手动移动。
```

**「已导入」不等于「已放到节点」。** 挂上之前不能写「已放入」「已发布到」。

## 失败处理

| 报错 | 原因 | 处理 |
| --- | --- | --- |
| `code=99991672` / 403 | 无节点编辑权限 | 停止，列出所需权限；不重试同一参数 |
| `code=131006` | 节点不存在 | 重新解析 `target_node` |
| `code=429` / `99991400` | 限频 | 指数退避重试，最多 5 次 |
| `画板块未返回 whiteboard token` | 画板插入失败 | 已自动回滚，保留原代码块 |
| `解析成功但无节点` | Mermaid 语法被 PlantUML 拒绝 | 换 `syntax_type` 重试；三级都失败则保留原代码块 |

**连续 2 次同类失败就停下来报告**，不要换参数硬试。

## 更新已有文档

| 情况 | 做法 |
| --- | --- |
| 有 `delete` + `insert` 能力（当前有） | 删除目标块，在原 index 插入新块 |
| 只想改一段纯文本 | `text --doc <t> --block <id> --text "<新内容>"` |
| 需要整体重写 | 建议新建节点 + 旧节点标废弃，不要反复原地改 |

`text` 命令只支持纯文本块，含公式或复杂样式的块要用「删 + 插」。

## 完成后必须报告

一条都不能省：

1. 走了哪条路径（B 完整 / A 降级），为什么。
2. 建了几个节点，各自 `node_token` 与标题。
3. 每篇写入的块数，与源文件顶层块数是否一致。
4. 公式：独立块 N、行内 M、失败 K（附位置）。`K > 0` 时不得声称「已全部转换」。
5. 画板：成功 N 张（各附节点数）、保留 M 张（附原因）、WaveDrom 跳过 P 张。
6. 交叉引用：替换 N 处，残留 M 处（附原因）。
7. 未能完成的项，以及需要用户拍板的事项。
