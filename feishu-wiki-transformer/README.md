# feishu-wiki-transformer

把散落各处的文档转制成**同一套骨架、同一套元数据、同一套排版**的飞书 Wiki 文档，
并把本地 Markdown 副本与 catalog 索引一并维护好。

只做一件事：**让文档变成可被高效检索的结构**。
不做检索问答，不做语义扩写，不改源文件。

---

## 目录

- [它是什么 / 不是什么](#它是什么--不是什么)
- [它解决的具体问题](#它解决的具体问题)
- [5 分钟上手](#5-分钟上手)
- [输入契约](#输入契约)
- [SOP 历程](#sop-历程)
- [产物长什么样](#产物长什么样)
- [检索设计](#检索设计)
- [索引与增量](#索引与增量)
- [当前能力边界](#当前能力边界)
- [文件清单](#文件清单)
- [偏离说明](#偏离说明)
- [假设清单](#假设清单)

> 「检索设计」「索引与增量」两节只适用于批量归档模式；直出模式不涉及。

---

## 它是什么 / 不是什么

**是**：一份文档转制的两种走法。

| | 批量归档模式 | 直出模式 |
| --- | --- | --- |
| 场景 | 「把这批文档整理进知识库」 | 「把这段内容总结后发到 XX 节点」 |
| 输入 | 文件夹 / 多文件 / 一批 URL | 一段纯文本 / 单个文档 / 单个 URL |
| 维护分类与索引 | 是 | **否** |
| 产物 | 飞书文档 + 本地副本 + catalog | 只有一篇飞书文档 |
| 改写尺度 | 只重排不压缩 | 按用户要求总结压缩 |

批量模式每篇带固定元数据，能被标题、摘要、别名、系统名四条路径命中。
直出模式不问分类、不建索引、不分 ID——用户要的是把内容放过去，不是入库。

**不是**：

| 不做 | 为什么 |
| --- | --- |
| 检索问答 | 下游 Skill 的职责 |
| 语义扩写、补写原文没有的内容 | 转制不是创作，见「事实保真」 |
| 修改或移动源文件 | 源只读是硬约束 |
| 替源文档纠错 | 发现疑点只提示不修改 |
| 把飞书已有文档反向导出 | 单向链路，飞书是事实源 |
| 向量库 | 用目录 + 元数据 + 关键词的原生能力 |

---

## 它解决的具体问题

批量文档进飞书后常见的四种失效，本 Skill 各有一道闸门：

| 失效 | 表现 | 闸门 |
| --- | --- | --- |
| **内容失真** | 转制时顺手「优化」了原文，结论被加强或改写 | S3 保真闸门 + 允许/禁止改写清单 |
| **检索不通** | summary 写成目录、标题全是「说明」，搜不到 | S7 检索经济性抽测 |
| **渐进失效** | 每节首句依赖上文，单读一节看不懂 | S7 渐进式加载三问 |
| **索引漂移** | 文档写了但 catalog 没更，检索里不存在 | S6 硬性收尾 + `--check` |

---

## 5 分钟上手

### 直出模式（一条内容）

不用跑任何脚本。判模式 → 定尺度 → 整理 → 排版 → 导入，两步 SOP 说完。
例子见 `examples/direct-output.md`。

```bash
# 只有表格要算列宽时才需要脚本
python ./feishu-wiki-transformer/scripts/table_layout.py --file 正文.md
```

### 批量归档模式

所有命令在 Skill 目录下执行（或写全路径）。

```bash
S=./feishu-wiki-transformer/scripts
ROOT=./feishu-wiki          # 本地副本根
```

#### 第 1 步 · 盘点源

```bash
python $S/scan_source.py D:/docs/网络接入
```

输出 JSON：每个文件的 `state`（`ok` / `needs_ocr` / `corrupt` / `encoding_error` / `unsupported`）、
`sha1`、批次数。只有 `ok` 的进入转制。

#### 第 2 步 · 按 S1–S7 走流程

Agent 按 `SKILL.md` 的 SOP 表逐阶段加载，一次只读当前阶段的 SOP。
先试跑 5 篇，确认规则再全量。

#### 第 3 步 · 排版检查

```bash
python $S/table_layout.py --file 飞书正文.md
```

输出每列权重、百分比、建议像素宽（总宽 720），并报出超宽/超列/超行的表。

#### 第 4 步 · 索引

```bash
python $S/merge_catalog.py --root $ROOT --merge batch.json
python $S/merge_catalog.py --root $ROOT --render-index
python $S/merge_catalog.py --root $ROOT --check --lint
```

三步都要跑。`--check` 退出码 0 才算完成。

#### 第 5 步 · 发布前严格检查

```bash
python $S/merge_catalog.py --root $ROOT --check --lint --strict-lint
```

`--lint` 默认只是提示，`--strict-lint` 把检索经济性提示也当失败。

---

## 输入契约

**先判模式，再校验字段。** 判错模式会做无用功（直出任务却建 catalog），
或丢掉该做的事（批量任务却没维护索引）。

```
用户给「一批文件/文件夹/多个 URL」+「归档/入库/整理到知识库」  → 批量
用户给「一段文本/单个文档/单个 URL」+「总结/整理/发到 XX 节点」  → 直出
用户给了明确的单个落点节点，没提分类                          → 直出
拿不准                                                      → 问一句
```

### 批量归档模式

| 字段 | 必填 | 取值 | 缺省 |
| --- | --- | --- | --- |
| `input` | 是 | 文件夹 / 文件 / 文档 URL | 弹窗 |
| `target_space` | 是 | 知识空间 URL + 目标父节点名 | 只给空间时读节点后弹窗 |
| `catalog` | 否 | 分类清单 / `catalog.json` / 分类枚举 | 三级兜底自动推导 |

### 直出模式

| 字段 | 必填 | 取值 | 缺省 |
| --- | --- | --- | --- |
| `content` | 是 | 对话里的纯文本 / 文件 / 文档 URL | 弹窗：内容在哪？ |
| `target_node` | 是 | 节点 URL 或「空间 + 节点名」 | 读空间顶层节点让用户选 |

只有两项。**没有 `catalog`**，不做分类，不建索引，不分 ID。
一段纯文本直接处理，**不要**要求用户打包成文件、也**不要**去跑扫描脚本。

### 整理尺度（直出模式）

用户措辞决定改到什么程度。判错这一步，产物就错了。

| 用户说 | 尺度 | 做法 |
| --- | --- | --- |
| 「整理一下」 | 无损 | 分段加标题、列表化、表格化，内容一条不删 |
| 「总结」「提炼」 | 有损 | 保留结论与数据，压缩叙述 |
| 「总结成 300 字 / 五条」 | 有损 + 硬约束 | 按量级输出，超了要说明取舍 |
| 只说「放到 XX 下」 | 无损 | 等同「整理一下」 |

**没明确尺度时默认无损**：删掉的信息找不回来，多留几段只是稍长。

### 分类的三级兜底

> 仅批量归档模式。

```
① 用户给的 catalog
② 目标父节点现有子节点
③ assets/taxonomy.yaml 内置通用分类
```

只取一级，不混合。推导结果显示在输出第 1 节「分类依据」。

---

## SOP 历程

**一次只加载当前阶段的 SOP**，不要预读全部。

### 批量归档模式

| 阶段 | 交付物 | 闸门 |
| --- | --- | --- |
| S1 输入与盘点 | 输入快照 + 文件清单 | 必填齐全、源可读 |
| S2 分类判定 | 每篇落位与类型 | 分类来源可追溯 |
| S3 逐篇转制 | 飞书正文 + 本地 `.md` | 事实保真、骨架完整 |
| S4 排版校验 | 修正后的正文 | R1–R7 全过 |
| S5 落库与回填 | 导入结果 + `node` | 未虚报落库 |
| S6 索引更新 | catalog + 索引页 | 双向一致、无孤儿 |
| S7 产物验收 | 验收报告 | 检索指标达标 |

S6 是硬性收尾：只写文档不更索引 = 这篇在检索里不存在。

### 直出模式

| 阶段 | 交付物 | 闸门 |
| --- | --- | --- |
| D1 内容整理 | 整理后的正文 | 尺度与用户措辞一致、事实保真 |
| D2 排版校验 | 修正后的正文 | R1–R7 全过 |
| D3 落库 | 导入结果 | 未虚报落库 |

直出模式**不加载** S1、S2、S5、S6、S7。全程读 `sops/direct-output.md` 与
`sops/04-format-check.md` 两个文件就够。

---

## 产物长什么样

### 批量归档模式

```
feishu-wiki/
├── 30-流程与规范/vpn-cannot-connect.md    # 全文副本 + YAML frontmatter
├── catalog.json                           # 唯一索引
└── index/30-流程与规范.md                 # 可导入飞书的索引页
```

本地副本：

```markdown
---
id: KB-SOP-004
title: VPN 连接失败排查
summary: 区分证书过期与网络不通两类原因，给出在家连接 VPN 的排查步骤。
category: 30-流程与规范
type: troubleshooting
aliases: [VPN连不上, 证书已过期, SSL VPN]
question_examples: [在家连不上公司VPN怎么办, ...]
...
node: "TBD"
---

# VPN 连接失败排查

| **文档ID** | KB-SOP-004 | ...
```

飞书正文：去掉 frontmatter 与 H1（标题由节点提供），其余相同。

索引页四个视图：

| 视图 | 表头 | 解决什么 |
| --- | --- | --- |
| 按任务 | 你要办的事 / 文档 / 适用对象 / 备注 | 知道要做什么 |
| 按症状 | 现象或报错关键词 / 本篇覆盖什么 / 文档 / 类型 | 已经出错了 |
| 按系统 | 系统或工具 / 用途 / 相关文档 | 知道系统名 |
| 全部 | 按分类分组，`标题 — summary` | 通读盘点 |

### 直出模式

只有一篇飞书文档。不写本地副本、不写 catalog、不生成索引页、不分配文档 ID。

用户额外要求留本地副本时，写到用户指定的位置，文件名用它给的标题。

---

## 检索设计

> 本节只适用于批量归档模式。直出模式不参与检索设计。

四层渐进式加载，每层都能提前退出：

```
L1 分类节点标题       → 这个域跟我有关吗？     （0 次正文读取）
L2 summary + 属性表   → 这篇讲的是我的问题吗？ （读前 ~200 字）
L3 H2 标题 + 首句     → 我要的内容在哪一节？   （读标题 + 首句）
L4 该节正文           → 具体怎么做。           （只读一节）
```

文档结构决定 L1–L2，`summary` / 标题 / 分类决定要读几篇。两者都要压。

### 三条最容易写错的

| 字段 | 错 | 对 |
| --- | --- | --- |
| `summary` | `本文介绍 VPN 的安装、配置和常见问题。` | `区分证书过期与网络不通两类原因，给出排查步骤。` |
| `aliases` | 5 条同义词变体 | 覆盖报错原文 / 口语 / 缩写三类 |
| H2 标题 | `其他` `说明` `概述` | `证书过期的处理` `验证是否成功` |

细则在 `references/retrieval-design.md`。

---

## 索引与增量

> 本节只适用于批量归档模式。直出模式不涉及 catalog。

`catalog.json` 是唯一状态载体。任何写入都必须同批更新它。

### 增量标准流程

```bash
python $S/merge_catalog.py --root $ROOT --merge batch.json
python $S/merge_catalog.py --root $ROOT --render-index
python $S/merge_catalog.py --root $ROOT --check
```

三步都要跑。最容易漏的三件事：

1. 只处理新文档，忘了 `sha1` 变了的旧文档需要 update。
2. 更新了 catalog 但没重建索引页，检索仍指向旧链接。
3. 忘了推进 `id_seq`，下次分配撞号。

### 四种写入行为

| 情况 | 判据 | 行为 |
| --- | --- | --- |
| 新建 | `source` 与 `path` 都未命中 | 追加 + 分配 ID |
| 内容更新 | `source` 命中，`sha1` 变 | 更新元数据，`id` 不变 |
| 仅移动 | `source` 命中，`path` 变 | 更新 `path`/`category` |
| 源消失 | `source` 命中，源读不到 | `status: archived`，保留条目 |

**源消失不删条目**：文档承载历史知识。确实要清理时列清单、等确认。

---

## 落库能力

### 两条路径

| 路径 | 工具 | 能力 |
| --- | --- | --- |
| **B. 桥接工具**（首选） | `scripts/lark-wiki.js` | 建节点 + 写块 + 挂载 + 公式 + 画板，**完整闭环** |
| A. MCP 原生（降级） | `docx_builtin_import` | 只能新建到「我的空间」，挂不进 wiki |

MCP 侧只有读取和导入：`wiki_v2_space_getNode`、`wiki_v1_node_search`、
`docx_v1_document_rawContent`、`docx_builtin_import`。**没有**节点创建与块级写入，
所以写入要靠桥接工具走 node-sdk。

### 桥接工具

```bash
# 1. 建节点（在指定父节点下）
./scripts/lark.sh node-create --space <space_id> --parent <node_token> --title "<标题>"

# 2. Markdown → 飞书块
node scripts/md2blocks.js 正文.md blocks.json

# 3. 写入（用 node-create 返回的 obj_token）
./scripts/lark.sh insert --doc <obj_token> --index 0 --json blocks.json

# 其他
./scripts/lark.sh blocks  --doc <obj_token> --tree
./scripts/lark.sh mermaid --doc <obj_token> --index <n> --code-file <x.mmd>
./scripts/lark.sh node-list --space <space_id> --parent <node_token>
```

### 块结构三条硬约束（实测）

1. **嵌套只能用 `children`**，写 `parent_id` 会报 `open schema mismatch`。
2. **表格用 `children` 挂单元格**，数量 = `row_size × column_size`，行优先。
3. **`text` / `code` 块要带 `style: {}`**，缺了会 schema 校验失败。

`children_id`（顶层块）与 `descendants`（全部块）是两个独立字段，别混。

依赖 `@larksuiteoapi/node-sdk`，脚本会自动向上查找已安装目录；
找不到时设 `LARK_SDK_DIR` 指向该目录。

凭据由 `lark.sh` 从 `claude mcp get lark-mcp` 读取并直接传给子进程，**不回显、不落盘**。
也可以用 `LARK_APP_ID` / `LARK_APP_SECRET` 环境变量显式提供。

### 降级时的口径

`docx_builtin_import` 挂不到 wiki 节点，文档在「我的空间」。必须如实说：

```
已导入：{标题}
  目标位置：{空间} / {节点}
  链接：{url}
⚠️ 当前环境无法直接挂到「{节点}」，需在飞书里手动移动。
```

**「已导入」不等于「已放到节点」。** 见 `references/publishing.md`。

---

## 文件清单

| 文件 | 职责 | 加载时机 |
| --- | --- | --- |
| `SKILL.md` | 主入口：两种模式、输入契约、SOP 表、硬规则 | 始终 |
| `sops/direct-output.md` | 直出模式全程：判尺度、整理、落库 | D1 / D3 |
| `sops/01-intake.md` | 校验输入、解析目标、盘点源 | S1 |
| `sops/02-classify.md` | 分类、类型、标题、查重、ID | S2 |
| `sops/03-transform.md` | 分段标注、拆篇、元数据、骨架、保真改写 | S3 |
| `sops/04-format-check.md` | R1–R7 执行顺序与检查清单 | S4 与 D2 |
| `sops/05-publish.md` | 导入、引用替换、回填、失败处理 | S5 |
| `sops/06-index.md` | catalog 合并、索引渲染、校验 | S6 |
| `sops/07-acceptance.md` | 三项验收与量化信号 | S7 |
| `references/input-contract.md` | 模式判定、字段定义、三种 input 形态、target 解析 | 判模式 / 校验输入时 |
| `references/taxonomy.md` | 三级兜底、判定顺序、命名、重复与互链 | 定分类时 |
| `references/frontmatter-and-body.md` | 属性表、frontmatter、类型骨架、改写边界 | 写正文时 |
| `references/feishu-formatting.md` | R1–R7 细则、表格列宽算法 | 排版时 |
| `references/retrieval-design.md` | 四层加载、summary/aliases/H2 设计、验收指标 | 设计检索时 |
| `references/indexing.md` | catalog 结构、增量、查重、校验项 | 更新索引时 |
| `references/publishing.md` | 两条落库路径、建节点、写块、公式、Mermaid、权限 | 落库时 |
| `references/troubleshooting.md` | 格式支持、乱码、扫描件、加密、超大文件 | 解析异常时 |
| `examples/end-to-end.md` | 批量模式：4 篇杂文档完整流程正例 | 需要批量例子 |
| `examples/direct-output.md` | 直出模式：纯文本 / 文档链接 / 指定结构三例 | 需要直出例子 |
| `examples/anti-patterns.md` | 6 类 34 条真实踩过的坑 | 要知道什么会出错 |
| `assets/taxonomy.yaml` | 内置分类、类型骨架信号、阈值 | 脚本运行时 |
| `assets/quality-gates.yaml` | 所有质量阈值（可调的人工关口） | 脚本运行时 |
| `scripts/scan_source.py` | 扫描源，产出清单 + sha1 + state | S1 |
| `scripts/table_layout.py` | 表格列宽分配 + 超限告警 | S4 |
| `scripts/merge_catalog.py` | catalog 合并 / 索引渲染 / 一致性校验 | S6 |
| `scripts/lark-wiki.js` | 飞书写入：建节点 / 写块 / 公式 / Mermaid 转画板 | S5 / D3 |
| `scripts/lark.sh` | 凭据包装，从 MCP 配置取值后调用上面的脚本 | S5 / D3 |
| `scripts/md2blocks.js` | Markdown → 飞书块 JSON（含表格、公式、加粗） | S5 / D3 |

脚本仅依赖标准库；`pyyaml` 缺失时自动降级为内置默认值。

---

## 偏离说明

### D1 · 去掉「转制日期」字段

日期对检索没有价值，且每次都要填。改为需要时取当天，只落在「更新日期」与变更记录里。

### D2 · 分类从「固定 IT 十类」改为三级兜底

原提示词把 10 个 IT 类目写死。但这是通用文档转制 Skill，硬编码分类会让它只能用于一个库。
改为 catalog → 目标目录 → 内置通用分类，只取一级。

### D3 · 输入从 11 个字段压到 3 个（直出模式压到 2 个）

源标题、源 URL、源正文、输出模式、术语表、目标父节点都能从已有信息推导或固定，
不应让用户每次填。批量模式降为 3 个字段（必填 2 个），直出模式只有 2 个字段。

### D3b · 新增直出模式，跳过全部索引机制

原设计只有一条路径：任何输入都走分类 → catalog → 索引。
但「把一段话发到某个节点」是最常见的用法，走完整流程是纯粹的负担——
用户等五分钟拿到一份五节报告，而他只是想把一段文字放上去。

直出模式因此跳过 S1/S2/S5/S6/S7：不分类、不分 ID、不查重、不写 catalog、不生成索引页。
代价是这些文档不进知识库检索——这正是用户的预期，他要的是落点，不是入库。

模式判定放在 SKILL.md 最前面，且 `references/input-contract.md` 给了判错两种方向的代价说明。

### D4 · 不产出 catalog 之外的「映射与待确认」独立章节

合并进输出的第 5 节，每条带默认处理方式。用户只需回「可以」或改一项，
而不是逐条回答问题。

### D5 · 落库从「只能导入」升级为「完整闭环」

最初受限于 MCP 只暴露了 `docx_builtin_import`，只能新建到「我的空间」，
硬规则 15 要求输出「待手动挂载清单」。

现已改为优先走 `scripts/lark-wiki.js`（node-sdk 调 wiki/docx/board 接口）：
建节点、写块、公式、Mermaid 转画板全部可做，S5 真正闭环。
`docx_builtin_import` 降为降级路径，仅在依赖或凭据不可用时使用。

节点创建、块写入、画板转换的接口形态均从 SDK 类型定义与实测调用确认，
不是推测。

### D5b · 从《飞书知识库文档整理器》Prompt 中蒸馏的规则

来源材料的判定与采纳情况：

| 内容 | 判定 |
| --- | --- |
| `lark.sh` / `insert` / `mermaid` 工具链 | ✅ 采纳，封装为 `scripts/lark-wiki.js` |
| wiki 节点 `create` 参数（`space_id` + `parent_node_token` + `obj_type`） | ✅ 采纳，从 SDK 类型定义核实 |
| 公式存 `equation.content` 且不含定界符 | ✅ 采纳，替换原推测写法 |
| 三种残留判据（裸 `$$` / 裸 `$` / 空 `equation`） | ✅ 采纳，写入 R7-F 验收口径 |
| Mermaid 三步链 + 回滚铁律 | ✅ 采纳 |
| WaveDrom 不适用画板转换 | ✅ 采纳 |
| `syntax_type` 2→1→0 降级 | ✅ 采纳 |
| 限频 3 次/秒、`429`/`99991400` 指数退避 | ✅ 采纳 |
| 「样板对齐」（先解析一份参照文档，后续全篇套用） | ⚠️ 改造为通用原则，不绑定具体资料 |
| `{{组号}}`、`AIIC-W01`、`芯片设计学习计划`、D01–D07、15 篇 | ❌ 丢弃——另一业务场景的实例，与本 Skill 无关 |
| 「只出 Prompt 不执行」的元说明、假设清单、改动对照 | ❌ 丢弃——是上轮生成 Prompt 的过程记录 |

### D6 · 引入轻量脚本而非纯提示词

列宽计算、catalog 合并、一致性校验靠模型自律不可靠，且每次都消耗上下文。
Python 脚本仅依赖标准库；`lark-wiki.js` 需要 `@larksuiteoapi/node-sdk`。

### D7 · 不做 Word/PDF 解析器

解析交给 Agent 已有的读取能力。`scan_source.py` 只负责「列出有什么、哪些能读」，
不承担解析职责——这与 `funding-doc-structurer` 的完整流水线是刻意的分野。

---

## 假设清单

### A1 · 单批 ≤50 篇

超出后上下文与人工确认成本陡增。超过时先出清单让用户分批。
`assets/quality-gates.yaml` 的 `batch` 阈值可调。

### A2 · 飞书是唯一事实源

本地副本是派生产物，可随时删除重建。冲突时以飞书为准。

### A3 · 分类结构变更需人工确认

脚本不会自动新增顶层分类。`assets/taxonomy.yaml` 是刻意的人工关口。

### A4 · 检索抽测需要真实问法

S7 的 70% 命中率要求用用户口语提问，不能用文档原句——否则必然命中，测不出问题。

### A5 · 挂载由人工完成

当前环境无 wiki 写入能力，假定用户能接受「导入后手动拖动」这个环节。

### A6 · 源文档可能存在事实错误

策略是照原文转制 + 报告疑点，不改原文也不改产物。改不改由用户决定。

---

## 已知限制

1. **无法自动挂载**：导入的文档在「我的空间」，需手动移动。
2. **OCR 有误差**：手写体、复杂表格识别率低，关键数值需人工抽检。
3. **不做实体消歧**：同一系统两个叫法不会自动合并，需人工在 `aliases` 里补。
4. **列宽依赖 API 能力**：接口不支持设列宽时只能合并列或拆表。
5. **检索抽测是抽样**：10 条问法不能覆盖全部召回问题，只作趋势判断。
6. **`.doc` / `.ppt` 尽力而为**：纯 Python 解析可能失败，失败时给转换命令。
