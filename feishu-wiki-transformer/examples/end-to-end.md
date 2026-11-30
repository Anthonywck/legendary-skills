# 端到端正例：4 篇杂文档 → 飞书知识库

虚构数据，只示范流程与产物形态。源是一个真实工作中常见的「什么都有」的文件夹。

## 输入

```
input:        D:/docs/网络接入            （4 个文件，其中 1 个是截图）
target_space: https://xxx.feishu.cn/wiki/space/7412...  → 父节点「网络接入」
catalog:      （未填 → 三级兜底）
```

## S1 · 盘点

```bash
python scripts/scan_source.py D:/docs/网络接入
```

```json
{
  "kind": "dir",
  "files": [
    {"rel": "vpn说明.md",   "state": "ok",       "sha1": "a1b..."},
    {"rel": "wifi常见问题.docx", "state": "ok",  "sha1": "b2c..."},
    {"rel": "报错截图.png", "state": "needs_ocr", "sha1": "c3d..."},
    {"rel": "archive.zip",  "state": "ignored",  "sha1": "d4e..."}
  ],
  "counts": {"total": 4, "supported": 3, "ignored": 1},
  "batch_plan": {"batches": 1, "size": 50}
}
```

快照：

```
源：D:/docs/网络接入（4 个文件，支持 3 个，忽略 1 个压缩包）
目标：IT知识库整理 / 网络接入
分类依据：③ 内置兜底（目标父节点下无子节点）
计划：4 篇一次跑完（< 50）
```

## S2 · 分类

| 源 | 分类 | 类型 | 标题 | 文件名 | 动作 |
|---|---|---|---|---|---|
| `vpn说明.md` | 30-流程与规范 | troubleshooting | VPN 连接失败排查 | `vpn-cannot-connect.md` | create |
| `wifi常见问题.docx` | 30-流程与规范 | faq | 办公区 Wi-Fi 连接问题 | `wifi-faq.md` | create |
| `报错截图.png` | — | — | — | — | skip（需 OCR 后才能定） |

`报错截图.png` 进待确认：`[图片待补充] 需 OCR 后判定所属主题，暂不建文档`。

**判定过程**（简记）：
- 「VPN 连不上」→ 读者已经出错了 → `troubleshooting`
- 「Wi-Fi 常见问题」→ 带着具体问题找答案 → `faq`
- 两篇都涉及「接入」，但一篇是排障、一篇是问答，主题不同 → 不合并

## S3 · 转制（节选 VPN 篇）

本地 `30-流程与规范/vpn-cannot-connect.md`：

```markdown
---
id: KB-SOP-004
title: VPN 连接失败排查
summary: 区分证书过期与网络不通两类原因，给出在家连接 VPN 的排查步骤。
category: 30-流程与规范
type: troubleshooting
tags: [vpn, 远程办公, 证书]
aliases: [VPN连不上, 证书已过期, SSL VPN, 一直转圈]
question_examples: [在家连不上公司VPN怎么办, VPN提示证书已过期怎么处理, VPN一直转圈连不上]
systems: [SSL VPN]
audience: [全员]
applies_to: "Windows 10/11, macOS 13+"
owner: IT-基础架构
updated: 2026-11-20
status: active
origin: "D:/docs/网络接入/vpn说明.md"
source: ""
source_sha1: "a1b..."
node: "TBD"
related: ["30-流程与规范/wifi-faq.md"]
---

# VPN 连接失败排查
```

飞书正文（去 H1、去 frontmatter）：

```markdown
| **文档ID** | KB-SOP-004 |
| **类型** | 排障 |
| **适用对象** | 全员 |
| **更新日期** | 2026-11-20 |

> **结论**：先看报错。提示「证书已过期」就重新导入证书；一直转圈先换网络再试。

## 适用与不适用

- 适用：在家或外网连接公司 VPN 失败。
- 不适用：公司内网 Wi-Fi 无法连接 → 转看《办公区 Wi-Fi 连接问题》。

## 快速判断

| **现象** | **最可能原因** | **处理入口** |
| --- | --- | --- |
| 提示「证书已过期」 | 客户端证书过期 | 情况 A |
| 一直转圈 / 超时 | 本地网络或 DNS | 情况 B |

...
```

**改了什么、没改什么**：

| 原文 | 产物 | 性质 |
| --- | --- | --- |
| 「最近很多同事在家连不上VPN」 | 删除 | 背景，非知识 |
| 「如果提示"证书已过期"，请重新导入证书」 | 「提示『证书已过期』→ 客户端证书过期 → 情况 A」 | 结构重排，语义不变 |
| 客户端下载地址 | 原样保留在「前置条件」 | 逐字保留 |
| 「如果一直转圈，先换网络试试」 | 「一直转圈/超时 → 本地网络或 DNS → 情况 B」 | 「试试」保留了不确定性 |

没做的：没有补「也可能是防火墙拦截」（原文没说）；没有把「试试」改成「必须」。

## S4 · 排版

```bash
python scripts/table_layout.py --file 飞书正文.md
```

```
L7  3 列 × 2 行
    现象               180px   25.0%  ██████
    最可能原因         200px   27.8%  ███████
    处理入口           340px   47.2%  ████████████
```

3 列、行数 2，无告警。

## S5 · 落库

```
docx_builtin_import(file_name="VPN 连接失败排查", markdown=正文)
→ {"document_id": "doxcnA1...", "url": "https://.../docx/doxcnA1..."}
```

2 篇都导入成功，`node` 仍为 `TBD`（当前环境无挂载能力）。

```text
已导入 2 篇，需移动到「IT知识库整理 / 网络接入」下：

  VPN 连接失败排查        https://.../docx/doxcnA1...
  办公区 Wi-Fi 连接问题   https://.../docx/doxcnB2...

（当前环境无 wiki 挂载权限，以上文档在「我的空间」根目录）
```

## S6 · 索引

批量文件 `batch.json`：

```json
[
  {"id": "KB-SOP-004", "title": "VPN 连接失败排查", "path": "30-流程与规范/vpn-cannot-connect.md",
   "category": "30-流程与规范", "type": "troubleshooting",
   "summary": "区分证书过期与网络不通两类原因，给出在家连接 VPN 的排查步骤。",
   "tags": ["vpn", "远程办公"], "aliases": ["VPN连不上", "证书已过期", "SSL VPN"],
   "audience": ["全员"], "systems": ["SSL VPN"], "status": "active",
   "updated": "2026-11-20", "origin": "D:/docs/网络接入/vpn说明.md",
   "source": "", "source_sha1": "a1b...", "node": "TBD", "related": []}
]
```

```bash
python scripts/merge_catalog.py --root ./feishu-wiki --merge batch.json
python scripts/merge_catalog.py --root ./feishu-wiki --render-index
python scripts/merge_catalog.py --root ./feishu-wiki --check --lint
```

```
【校验】文档 2 篇 / 磁盘 2 个
  ✓ 双向一致 / ID 唯一 / 无死链 / 无孤儿
```

## S7 · 验收

```
① 一致性  ✓ 通过
② 检索    ⚠ 小批量（2 篇），跳过抽测
③ 加载    ✓ 2/2
   · 「在家连不上VPN」只需读前 200 字即可判断相关性
   · 「一直转圈」由 H2「快速判断」一表定位

未达标 0 项。待确认 1 项：报错截图.png 需 OCR 后补建文档。
```

## 增量：三天后又来 3 篇

```bash
python scripts/scan_source.py D:/docs/网络接入-新增
```

其中 `vpn说明.md` 被改过（`sha1` 变了）：

| 情况 | 判定 | catalog 动作 |
| --- | --- | --- |
| `vpn说明.md` sha1 变化 | `source` 命中 | update，`id` 不变，刷新 summary/updated |
| `dns排错.md` 新文件 | 未命中 | create，分配 `KB-SOP-005` |
| `旧版vpn.txt` 与已有文档 title 相同 | 疑似重复 | 只标待确认，不合并 |

三条命令依次跑：`--merge` → `--render-index` → `--check`。少跑一条索引就会落后。
