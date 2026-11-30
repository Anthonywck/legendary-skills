# S6 · 索引更新

**目标**：让 catalog 与磁盘、飞书三处保持一致，让每篇文档都能被检索到。
**交付物**：更新后的 `catalog.json` + 重建的索引页。

**这一步决定了「转制是否完成」。** 只写文档不更索引 = 这篇在检索里不存在。

## 步骤

```
1. 组装本批条目（create / update / skip / deprecate）
2. 一次写入 catalog.json
3. 重建受影响的索引页
4. --check 校验
```

## 1. 组装条目

把 S2 的分类结果 + S3 的元数据 + S5 的 node 合成 catalog 条目。

| 本批情况 | catalog 动作 | 本地文件 |
| --- | --- | --- |
| 新建 | 追加 + 分配 ID | 新建 |
| `source` 命中且 `source_sha1` 变 | 更新元数据，`id` 不变 | 覆盖 |
| `source` 命中但 `path` 变 | 更新 `path`/`category` | 移动 |
| `source` 读不到 | `status: archived` | 保留 |

**源消失不删条目**：文档承载历史知识，源被误删不该让结论凭空消失。
确实要清理时列清单、等确认。

## 2. 一次写入

```bash
python scripts/merge_catalog.py --merge batch.json
```

**不要逐篇写**：中途失败会留下「写了 7 条、第 8 条失败」的半更新状态。
一次写入保证失败时 catalog 仍是上一版完整状态。

脚本行为：

| 参数 | 作用 |
| --- | --- |
| `--merge <json>` | 合并一批条目，按 `source` 判 create/update |
| `--render-index` | 从 catalog 重建索引页 |
| `--check` | 四项一致性校验 |
| `--dry-run` | 只报告不写盘 |

## 3. 重建索引页

```bash
python scripts/merge_catalog.py --render-index
```

索引页 `index/{分类}.md` 由 catalog 派生，**不要手写**。
四个视图（任务 / 症状 / 系统 / 全部），结构见 `references/retrieval-design.md`。

渲染规则：

- 每视图一张表，列数 ≤4。
- 「全部」按 `category` 分组，组间 H2 分隔。
- 只收 `status != archived`；`archived` 单独一表放页尾。
- 每行 `标题 — summary`，不写解释段落。

## 4. 校验

```bash
python scripts/merge_catalog.py --check
```

| 检查 | 判据 |
| --- | --- |
| 双向一致 | catalog 每个 `path` 在磁盘存在；磁盘每个 `.md` 在 catalog |
| ID 唯一 | 无重复 `id`；`id_seq` ≥ 实际最大值 |
| 索引无死链 | `index/*.md` 每条链接目标存在 |
| 无孤儿 | 每篇至少在索引页出现一次 |

任一不通过，退出码 1，**不得声明完成**。

## 闸门

- [ ] catalog 与磁盘双向一致
- [ ] 无重复 ID，`id_seq` 已推进
- [ ] 索引页由脚本生成，未手改
- [ ] 无孤儿文档
- [ ] `--check` 退出码 0

## 增量作业时特别注意

用户说「又加了几篇」「改完了更新一下」时，最容易漏的三件事：

1. **只更新新文档，忘了刷新被改动的旧条目**——`source_sha1` 变了就是 update。
2. **忘了重建索引页**——catalog 更新了但索引页还是旧的，检索仍指向旧链接。
3. **忘了推进 `id_seq`**——下次分配会撞号。

增量的标准流程：`--merge` → `--render-index` → `--check`，三步都要跑。

## 常见偏差

| 偏差 | 后果 | 纠正 |
| --- | --- | --- |
| 手改索引页 | 下次渲染被覆盖 | 改 catalog 再重渲染 |
| 逐篇写 catalog | 半更新状态 | 一次写一批 |
| 删除源已失联的条目 | 历史结论消失 | 标 `archived` 保留 |
| 复用手改的 `id` | 与 `id_seq` 冲突 | 只通过脚本分配 |
