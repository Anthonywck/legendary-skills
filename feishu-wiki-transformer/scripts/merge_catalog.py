#!/usr/bin/env python3
"""catalog.json 的合并、索引渲染与一致性校验。

用法:
    python merge_catalog.py --root ./feishu-wiki --merge batch.json
    python merge_catalog.py --root ./feishu-wiki --render-index
    python merge_catalog.py --root ./feishu-wiki --check [--lint]

三个动作可组合；按 merge → render-index → check 的顺序执行。

设计约束（见 sops/06-index.md）:
    - 一批一次写入，不逐篇写；写盘用临时文件 + 原子替换
    - ID 由 id_seq 分配，只增不减，废弃不复用
    - 索引页由 catalog 派生，不手改
    - --check 任一项不通过，退出码 1

只读写 --root 下的文件，不动源文件。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path

CATALOG_NAME = "catalog.json"
INDEX_DIR = "index"
CST = timezone(timedelta(hours=8))

DEFAULT_GATES = {
    "summary": {"max_chars": 120, "min_chars": 15,
                "max_prefix_dup_ratio": 0.5, "prefix_len": 8},
    "title": {"max_chars": 40, "import_name_max": 27,
              "banned_words": ["其他", "说明", "概述", "补充", "未分类", "临时"],
              "banned_patterns": [r"^问题\s*\d+$", r"^\d+$"]},
    "body": {"max_h2": 8, "h2_banned_words": ["其他", "说明", "概述", "补充"]},
    "aliases": {"min_count": 3},
}

REQUIRED_FIELDS = [
    "id", "title", "path", "category", "type", "summary",
    "tags", "aliases", "question_examples", "audience", "systems",
    "status", "updated", "origin", "source", "source_sha1", "node", "related",
]


# ---------------------------------------------------------------- io

def load_catalog(root: Path) -> dict:
    p = root / CATALOG_NAME
    if not p.exists():
        return {"version": 1, "space": "", "space_id": "",
                "updated_at": "", "id_seq": {}, "docs": []}
    with p.open(encoding="utf-8") as f:
        return json.load(f)


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def save_catalog(root: Path, cat: dict) -> None:
    cat["updated_at"] = datetime.now(CST).replace(microsecond=0).isoformat()
    cat["docs"].sort(key=lambda d: d.get("path", ""))
    atomic_write(root / CATALOG_NAME,
                 json.dumps(cat, ensure_ascii=False, indent=2) + "\n")


# ---------------------------------------------------------------- merge

def next_id(cat: dict, category: str, code_map: dict) -> str:
    """按分类分配下一个 ID。未登记的分类用 REF 兜底。"""
    code = code_map.get(category, "REF")
    seq = cat["id_seq"].get(code, 0) + 1
    cat["id_seq"][code] = seq
    return f"KB-{code}-{seq:03d}"


def merge(root: Path, batch_path: Path, dry_run: bool) -> dict:
    cat = load_catalog(root)
    code_map = load_code_map(root)

    with batch_path.open(encoding="utf-8") as f:
        batch = json.load(f)
    entries = batch if isinstance(batch, list) else batch.get("docs", [])

    by_source = {d.get("source"): i for i, d in enumerate(cat["docs"]) if d.get("source")}
    by_path = {d.get("path"): i for i, d in enumerate(cat["docs"]) if d.get("path")}

    created, updated, unchanged, conflicts = [], [], [], []

    for e in entries:
        src = e.get("source")
        # 1) source 命中 → 内容更新
        if src and src in by_source:
            doc = cat["docs"][by_source[src]]
            if doc.get("source_sha1") == e.get("source_sha1"):
                unchanged.append(doc["id"])
            else:
                for k in ("title", "summary", "tags", "aliases",
                          "question_examples", "audience", "systems", "status",
                          "updated", "source_sha1", "origin", "path",
                          "category", "type"):
                    if k in e:
                        doc[k] = e[k]
                updated.append(doc["id"])
            continue

        # 2) path 命中但 source 不同 → 冲突，不覆盖
        if e.get("path") in by_path:
            conflicts.append({"path": e["path"], "reason": "path 已被占用"})
            continue

        # 3) 新建
        doc = {k: e.get(k) for k in REQUIRED_FIELDS}
        doc["related"] = e.get("related", [])
        doc["node"] = e.get("node", "TBD")
        doc["status"] = e.get("status", "active")
        if not doc["id"]:
            doc["id"] = next_id(cat, doc["category"], code_map)
        else:
            # 显式给了 ID：推进 id_seq 避免后续撞号
            try:
                code, seq = doc["id"].split("-")[1], int(doc["id"].split("-")[2])
                cat["id_seq"][code] = max(cat["id_seq"].get(code, 0), seq)
            except (IndexError, ValueError):
                pass
        cat["docs"].append(doc)
        by_path[doc["path"]] = len(cat["docs"]) - 1
        created.append(doc["id"])

    if not dry_run:
        save_catalog(root, cat)

    return {"created": created, "updated": updated,
            "unchanged": unchanged, "conflicts": conflicts}


def load_code_map(root: Path) -> dict:
    """从 assets/taxonomy.yaml 读 category -> code；读不到用内置兜底。"""
    fallback = {
        "00-导航": "NAV", "10-产品与业务": "PRD", "20-技术与研发": "DEV",
        "30-流程与规范": "SOP", "40-制度与合规": "CMP", "50-参考与归档": "REF",
    }
    agy = root.parent / "assets" / "taxonomy.yaml"
    if not agy.exists():
        return fallback
    try:
        import yaml  # 可选依赖
        data = yaml.safe_load(agy.read_text(encoding="utf-8")) or {}
        m = {c["key"]: c["code"] for c in data.get("categories", [])
             if "key" in c and "code" in c}
        return m or fallback
    except Exception:
        # 无 pyyaml 时用极简正则提取，避免硬依赖
        import re
        text = agy.read_text(encoding="utf-8")
        pairs = re.findall(r'-\s*key:\s*"([^"]+)"\s*\n\s*code:\s*(\w+)', text)
        return {k: v for k, v in pairs} or fallback


# ---------------------------------------------------------------- render

VIEWS = {
    "task": ("按任务查找", "| 你要办的事 | 文档 | 适用对象 | 备注 |"),
    "symptom": ("按症状查找", "| 现象/报错关键词 | 本篇覆盖什么 | 文档 | 类型 |"),
    "system": ("按系统查找", "| 系统或工具 | 用途 | 相关文档 |"),
}

SEP = "| --- | --- | --- | --- |"


def render_index(root: Path, only_category: str | None) -> list[str]:
    cat = load_catalog(root)
    live = [d for d in cat["docs"] if d.get("status") != "archived"]
    arch = [d for d in cat["docs"] if d.get("status") == "archived"]

    cats = sorted({d["category"] for d in live})
    if only_category:
        cats = [c for c in cats if c == only_category]

    written = []
    for c in cats:
        docs = [d for d in live if d["category"] == c]
        lines = [f"# {c}", ""]
        for key, (title, header) in VIEWS.items():
            rows = _view_rows(key, docs)
            if not rows:
                continue
            lines += [f"## {title}", "", header, SEP]
            lines += rows
            lines += [""]

        if not only_category:
            lines += ["## 全部文档", ""]
            for d in docs:
                lines.append(f"- [{d['title']}]({_link(d)}) — {d['summary']}")
            lines.append("")

        path = root / INDEX_DIR / f"{_slug(c)}.md"
        atomic_write(path, "\n".join(lines).rstrip() + "\n")
        written.append(str(path))

    if not only_category and arch:
        lines = ["# 归档", "", "| 标题 | 分类 | 状态 |", "| --- | --- | --- |"]
        lines += [f"| {d['title']} | {d['category']} | {d['status']} |" for d in arch]
        path = root / INDEX_DIR / "_archived.md"
        atomic_write(path, "\n".join(lines) + "\n")
        written.append(str(path))

    return written


def _view_rows(view: str, docs: list[dict]) -> list[str]:
    rows = []
    for d in docs:
        link = f"[{d['title']}]({_link(d)})"
        if view == "task":
            # 「你要办的事」取首条 question_examples（真实问法），没有则用标题
            qs = d.get("question_examples") or []
            task = qs[0] if qs else d["title"]
            rows.append(f"| {task} | {link} | {', '.join(d.get('audience', []))} | {d['type']} |")
        elif view == "symptom":
            # 只收排障与问答：操作指南/制度/参考没有「症状」入口
            if d["type"] not in ("troubleshooting", "faq"):
                continue
            kw = ", ".join(d.get("aliases", [])[:3])
            rows.append(f"| {kw} | {d['summary']} | {link} | {d['type']} |")
        elif view == "system":
            for s in d.get("systems", []) or ["（未标注）"]:
                rows.append(f"| {s} | {d['summary']} | {link} |")
    return rows


def _link(d: dict) -> str:
    node = d.get("node")
    return node if node and node != "TBD" else d["path"]


def _slug(category: str) -> str:
    # "30-流程与规范" -> "30-流程与规范"（保留中文，文件系统可接受）
    return category.replace("/", "-").strip() or "unnamed"


# ---------------------------------------------------------------- check

def check(root: Path, lint: bool, gates: dict) -> dict:
    cat = load_catalog(root)
    docs = cat["docs"]
    errors, warnings = [], []

    # 1) 双向一致
    paths_on_disk = {str(p.relative_to(root)).replace("\\", "/")
                     for p in root.rglob("*.md")
                     if INDEX_DIR not in p.relative_to(root).parts}
    cat_paths = {d.get("path", "") for d in docs}
    for p in cat_paths - paths_on_disk:
        errors.append(f"catalog 路径在磁盘不存在: {p}")
    for p in paths_on_disk - cat_paths:
        errors.append(f"磁盘文件不在 catalog 中（孤儿）: {p}")

    # 2) ID 唯一 + id_seq
    ids = [d.get("id") for d in docs]
    dup = {i for i in ids if ids.count(i) > 1}
    for i in dup:
        errors.append(f"ID 重复: {i}")
    for i in ids:
        try:
            code, seq = i.split("-")[1], int(i.split("-")[2])
        except (IndexError, ValueError, AttributeError):
            errors.append(f"ID 格式错误: {i}")
            continue
        if cat["id_seq"].get(code, 0) < seq:
            errors.append(f"id_seq 落后于实际 ID: {i}")

    # 3) 必填字段
    for d in docs:
        for f in REQUIRED_FIELDS:
            if f not in d:
                errors.append(f"{d.get('id', '?')} 缺字段: {f}")

    # 4) 索引无死链 + 无孤儿
    idx_dir = root / INDEX_DIR
    referenced = set()
    for ip in idx_dir.glob("*.md"):
        text = ip.read_text(encoding="utf-8")
        for d in docs:
            if d["path"] in text or (d.get("node") and d["node"] in text):
                referenced.add(d["id"])
        import re
        for m in re.finditer(r"\]\(([^)]+)\)", text):
            target = m.group(1)
            if target.startswith(("http://", "https://")):
                continue
            if not (root / target).exists() and target not in cat_paths:
                errors.append(f"{ip.name} 死链: {target}")
    orphans = {d["id"] for d in docs if d.get("status") != "archived"} - referenced
    for o in orphans:
        errors.append(f"孤儿文档（未被任何索引页引用）: {o}")

    # 5) lint：检索经济性
    if lint:
        warnings += lint_docs(root, docs, gates)

    return {"errors": errors, "warnings": warnings,
            "docs": len(docs), "paths": len(paths_on_disk),
            "orphans": sorted(orphans)}


def lint_docs(root: Path, docs: list[dict], gates: dict) -> list[str]:
    out = []
    gs, gt = gates.get("summary", {}), gates.get("title", {})
    import re
    banned = gt.get("banned_words", [])
    patterns = gt.get("banned_patterns", [])

    for d in docs:
        s = d.get("summary", "") or ""
        t = d.get("title", "") or ""

        if len(s) > gs.get("max_chars", 120):
            out.append(f"{d['id']} summary {len(s)} 字 > {gs['max_chars']}，可能是目录而非摘要")
        if len(s) < gs.get("min_chars", 15):
            out.append(f"{d['id']} summary 过短（{len(s)} 字），没说清问题")
        if len(d.get("aliases", [])) < gates.get("aliases", {}).get("min_count", 3):
            out.append(f"{d['id']} aliases 不足 {gates['aliases']['min_count']} 条")
        if any(w in t for w in banned):
            out.append(f"{d['id']} 标题含泛词: {t}")
        if any(re.search(p, t) for p in patterns):
            out.append(f"{d['id']} 标题无信息: {t}")
        if len(t) > gt.get("max_chars", 40):
            out.append(f"{d['id']} 标题 {len(t)} 字 > {gt['max_chars']}")

        # 正文结构
        md = root / d["path"]
        if md.exists():
            text = md.read_text(encoding="utf-8")
            h2 = re.findall(r"^##\s+(.+)$", text, re.M)
            if len(h2) > gates.get("body", {}).get("max_h2", 8):
                out.append(f"{d['id']} H2 数 {len(h2)} > {gates['body']['max_h2']}，建议拆篇")
            hbw = gates.get("body", {}).get("h2_banned_words", [])
            bad = [h for h in h2 if any(w == h.strip() for w in hbw)]
            if h2 and len(bad) / len(h2) > 0.3:
                out.append(f"{d['id']} {len(bad)}/{len(h2)} 个 H2 泛词，标题无信息")

    # summary 前缀重复率（按分类）
    by_cat: dict[str, list[str]] = {}
    for d in docs:
        by_cat.setdefault(d["category"], []).append((d.get("summary") or "")[:8])
    n = gs.get("prefix_len", 8)
    for c, prefixes in by_cat.items():
        if len(prefixes) < 3:
            continue
        most = max(prefixes.count(p) for p in set(prefixes))
        if most / len(prefixes) > gs.get("max_prefix_dup_ratio", 0.5):
            out.append(f"分类 {c} 有 {most}/{len(prefixes)} 篇 summary 前 {n} 字相同，模板化无区分度")
    return out


def load_gates(root: Path) -> dict:
    p = root.parent / "assets" / "quality-gates.yaml"
    if not p.exists():
        return DEFAULT_GATES
    try:
        import yaml
        return yaml.safe_load(p.read_text(encoding="utf-8")) or DEFAULT_GATES
    except Exception:
        return DEFAULT_GATES


# ---------------------------------------------------------------- main

def main() -> int:
    ap = argparse.ArgumentParser(description="catalog 合并 / 索引渲染 / 校验")
    ap.add_argument("--root", default="./feishu-wiki", help="本地副本根目录")
    ap.add_argument("--merge", metavar="BATCH_JSON", help="合并一批条目")
    ap.add_argument("--render-index", action="store_true", help="重建索引页")
    ap.add_argument("--category", help="配合 --render-index 只重建某个分类")
    ap.add_argument("--check", action="store_true", help="一致性校验")
    ap.add_argument("--lint", action="store_true",
                    help="额外做检索经济性检查（提示，不影响退出码）")
    ap.add_argument("--strict-lint", action="store_true",
                    help="把 lint 提示也当失败（发布前用）")
    ap.add_argument("--dry-run", action="store_true", help="只报告不写盘")
    args = ap.parse_args()

    root = Path(args.root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    rc = 0

    if args.merge:
        r = merge(root, Path(args.merge), args.dry_run)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        if r["conflicts"]:
            rc = 1

    if args.render_index:
        written = render_index(root, args.category)
        print(f"索引页已重建 {len(written)} 个:")
        for w in written:
            print("  -", w)

    if args.check:
        gates = load_gates(root)
        r = check(root, args.lint, gates)
        print(f"\n【校验】文档 {r['docs']} 篇 / 磁盘 {r['paths']} 个")
        if r["errors"]:
            print(f"\n错误 {len(r['errors'])} 项:")
            for e in r["errors"]:
                print("  ✗", e)
            rc = 1
        else:
            print("  ✓ 双向一致 / ID 唯一 / 无死链 / 无孤儿")
        if r["warnings"]:
            print(f"\n检索经济性提示 {len(r['warnings'])} 项:")
            for w in r["warnings"]:
                print("  ⚠", w)
            if args.strict_lint:
                rc = 1

    if not any([args.merge, args.render_index, args.check]):
        ap.print_help()
        return 2
    return rc


if __name__ == "__main__":
    sys.exit(main())
