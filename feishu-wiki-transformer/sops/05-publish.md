# S5 · 落库与回填

**目标**：把正文写进飞书知识库的指定节点，拿到链接，回填 catalog。
**交付物**：节点清单 + 块数核对 + 回填后的 `node` + 报告。

## 先探路径

```
node scripts/lark-wiki.js          → 能列命令 = 依赖 OK
./lark.sh node-list --space <id>   → 能返回   = 凭据 OK
```

- 两条都过 → 走**路径 B**（完整落库）。
- 任一不过 → 走**路径 A**（`docx_builtin_import` 降级），并如实说明位置问题。

能力细节见 `references/publishing.md`。

## 路径 B 执行顺序

```
1. 建全部节点（先目录，后文档）        → node-create
2. 建映射表：.md 路径 → node_token
3. 逐篇生成块 JSON（含公式与交叉引用）
4. insert 写入
5. blocks --tree 核对块数
6. Mermaid 逐图转换
7. 回填 node（同批）
```

**顺序不能乱**：先建完全部节点再替换引用，否则会插入一批指向 `TBD` 的链接。

## 1. 建节点

```bash
./lark.sh node-create --space <space_id> --parent <父节点> --title "<完整中文标题>"
```

- 返回两个 token：`node_token`（wiki 节点，用于链接与回填）、`obj_token`（文档本体，用于写块）。**别混用。**
- 标题用完整中文，不用文件名 slug。
- 建完先报节点清单，确认无误再进入写入。

## 2. 生成块 JSON

飞书正文不写 H1（标题由节点提供）。块类型与元素写法见 `references/publishing.md`。

写入前逐项确认：

- [ ] 首块是结论段或属性表
- [ ] 无 H1
- [ ] 公式用 `equation` 元素，`content` 内无 `$`
- [ ] 代码块有语言标注
- [ ] 交叉引用已按映射表替换

## 3. 写入与核对

```bash
./lark.sh insert --doc <obj_token> --index <n> --json blocks.json
./lark.sh blocks --doc <obj_token> --tree
```

**块数一致性**：源文件顶层块数 vs 飞书顶层块数，逐篇比对。
不一致就停下，找出多出来或少了什么，不要继续下一篇。

## 4. Mermaid

逐图处理，一条一条来：

```bash
./lark.sh blocks --doc <obj_token>            # 找 block_type=14 且以 flowchart/graph 开头的
./lark.sh get --doc <t> --block <id>          # 取源码
./lark.sh mermaid --doc <t> --index <n> --code-file <f.mmd>
node board-nodes.js <whiteboard_id>           # 校验 nodeCount
```

**删原代码块前必须确认 `nodeCount > 0`。** 这是不可妥协的一条。
画板插入后原代码块 index +1，删除时用新 index。

`wavedrom` 代码块不转，原样保留，报告里单列一行。

## 5. 回填

`node` 字段同批写入 catalog：

- 挂上了 → 写 wiki 节点链接（用 `node_token`）。
- 只有云文档链接、没挂 → 写 `TBD` 并列入报告。

## 路径 A（降级）

```bash
docx_builtin_import(file_name=<≤27字标题>, markdown=<正文>)
```

固定落在「我的空间」，**挂不进节点**。输出必须写成：

```
已导入：{标题}
  目标位置：{空间} / {节点}
  链接：{url}
⚠️ 当前环境无法直接挂到「{节点}」，需在飞书里手动移动。
```

## 失败处理

| 报错 | 处理 |
| --- | --- |
| 403 / `99991672` | 停止，列出所需权限；**不重试同一参数** |
| `131006` 节点不存在 | 重新解析目标节点 |
| `429` / `99991400` | 指数退避重试，最多 5 次 |
| 画板无 token / 无节点 | 已自动回滚；保留原代码块 |
| 块数不一致 | 停下比对，不要下一篇 |

**连续 2 次同类失败就停下来报告。**

## 闸门

- [ ] 走的是哪条路径，已说明原因
- [ ] 每篇块数与源文件一致
- [ ] 公式残留扫描：裸 `$$` / `裸 $` / 空 `equation` 均为 0，或有失败项已上报
- [ ] 每张画板删除代码块前都校验过 `nodeCount > 0`
- [ ] WaveDrom 原样保留
- [ ] 交叉引用已替换或明确列入报告
- [ ] `node` 有值或为 `TBD`，未虚报落库
- [ ] 失败项没有静默丢弃

## 常见偏差

| 偏差 | 后果 | 纠正 |
| --- | --- | --- |
| 用 A 却说「已放到节点下」 | 用户去节点找不到 | 区分导入与挂载 |
| `node_token` 与 `obj_token` 混用 | 写块失败或链接不通 | 写块用 obj，回填用 node |
| 先建文档边替换引用 | 插入一批 `TBD` 链接 | 先建完再替换 |
| 画板没校验就删代码块 | 内容永久丢失 | 铁律：nodeCount > 0 |
| 块数不一致还继续 | 后面全篇错位 | 停下比对 |
| 复用旧 index 连续插入 | 块插错位置 | 每次重新取块数 |
