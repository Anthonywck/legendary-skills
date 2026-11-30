# 索引与增量

`catalog.json` 是本 Skill 唯一的状态载体。**任何一次写入都必须同批更新它。**
只写文档不更索引 = 这篇文档在检索里不存在。增量写入尤其容易漏。

## catalog.json 结构

```json
{
  "version": 1,
  "space": "IT知识库整理",
  "space_id": "7xxxxxxxxxxxxxx",
  "updated_at": "2026-11-20T10:00:00+08:00",
  "id_seq": {
    "ACC": 12, "END": 4, "NET": 9, "COL": 3,
    "DEV": 21, "BIZ": 7, "SVC": 5, "SEC": 2, "REF": 18
  },
  "docs": [ /* 见 SKILL.md 的条目示例 */ ]
}
```

- `id_seq` 记录每个 CAT 已分配到的最序号。**只增不减**，废弃文档的 ID 不复用。
- `docs` 按 `path` 排序，保证同一批输入产出逐字节一致。

### 条目字段是契约

`scripts/merge_catalog.py` 的 `REQUIRED_FIELDS` 是唯一权威，缺任一项 `--check` 报错：

```
id  title  path  category  type  summary
tags  aliases  question_examples  audience  systems
status  updated  origin  source  source_sha1  node  related
```

`question_examples` 供索引页「按任务查找」视图取值——它是用户真实问法，
比标题更接近检索意图。新增/删除字段必须同时改：本文件、`SKILL.md` 示例、脚本常量。

## 条目的四种写入类型

| 场景 | 判据 | catalog 动作 | 本地文件 |
| --- | --- | --- | --- |
| 新建 | `path` 与 `source` 都不在 catalog | 追加 + 分配 ID | 新建 |
| 内容更新 | `source` 命中，`source_sha1` 变了 | 更新 `summary`/`tags`/`updated` 等，`id` 不变 | 覆盖 |
| 仅移动分类 | `source` 命中，`path` 变了 | 更新 `path`/`category`，其余不动 | 移动 |
| 源已消失 | `source` 命中，源文件读不到 | `status: archived`，条目保留 | 保留不删 |

**源消失不删条目**：文档承载的是历史知识，源被误删或搬走，不该让可检索的结论凭空消失。
确实要清理时列清单、等用户确认后显式删除。

## 查重（写入前必做）

新文档进 catalog 之前，按这个顺序查：

```
1. source 完全相同        → 内容更新，不新建
2. title 完全相同         → 疑似重复，比对正文
3. summary 语义高度重合   → 疑似重复，列待确认
4. aliases 有 2 条以上交集  → 可能同主题不同角度，互链而非合并
```

第 3、4 步只标记，不自动合并。合并是不可逆操作，必须人工确认。

## 索引页生成

`index/{分类}.md` 由 catalog 派生，**不要手写后忘了同步**：

```
python scripts/merge_catalog.py --render-index          # 全部重建
python scripts/merge_catalog.py --render-index --category 30-流程与规范
```

索引页结构见 `retrieval-design.md` 的「索引页」一节。渲染规则：

- 每个视图一张表，表头加粗，列数 ≤4。
- `全部文档` 视图按 `category` 分组，组间用 H2 分隔。
- 只收录 `status != archived` 的条目；`archived` 的单独一表放页尾。

## 增量流程（最重要的部分）

用户说「又加了几篇，更新进去」时：

```
1. scan_source.py 盘点新批次
2. 对每篇，按 source 在 catalog 里查：
     ├ 命中 → update（保留 id，刷新 summary/tags/updated/source_sha1）
     └ 未命中 → create（分配新 id）
3. 批量写入飞书
4. 回填本轮所有新文档的 node
5. 一次写入 catalog.json（不是逐篇写）
6. 重建受影响的索引页
7. 报告：新增 N / 更新 N / 跳过 N / 失效 N
```

**catalog 一次写、不逐篇写**：中途失败时 catalog 仍是上一版完整状态，
不会出现「写了 7 条、第 8 条失败、索引处于半更新」的坏状态。

**node 回填必须同批**：先把所有正文落完、拿到链接，再统一回填。
逐篇落库逐篇回填会在中途失败时留下一批 `TBD`。

## 校验

```
python scripts/merge_catalog.py --check
```

检查四项，任一不通过退出码 1：

| 检查 | 判据 |
| --- | --- |
| 双向一致 | catalog 里每个 `path` 在磁盘存在；磁盘每个 `.md` 在 catalog 里 |
| ID 唯一 | 无重复 `id`；`id_seq` 不小于实际最大值 |
| 索引无死链 | `index/*.md` 里每个链接目标存在 |
| 无孤儿 | 每篇至少在一个索引页出现 |

## 手改 catalog 的边界

允许：改 `summary`、`tags`、`aliases`、`status`、`owner`。
不允许：手改 `id`（会与 `id_seq` 冲突）、删 `source_sha1`（会导致重复转制）、改 `version`。

手改后跑一次 `--check` 再提交。
