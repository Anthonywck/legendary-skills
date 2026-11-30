#!/usr/bin/env python3
"""按内容长度计算 Markdown 表格的列宽分配。

用法:
    python table_layout.py < 正文.md
    python table_layout.py --file 正文.md [--json] [--total 720]

规则（与 references/feishu-formatting.md 的 R3 一致）:
    - 权重 = 该列单元格字符数的中位数，表头按 ×1.2 计入
    - 列宽 = total × 权重 / 权重总和
    - 单列下限 80px，上限 360px；超出上限的按比例分给其他列
    - 列数 > 6 时同时给出拆表建议

只做计算与报告，不修改输入文件。
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path

TOTAL_WIDTH = 720
MIN_COL = 80
MAX_COL = 360
MAX_COLUMNS = 6
MAX_ROWS = 15
MAX_CELL_CHARS = 80

SEP_RE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?\s*$")


def split_row(line: str):
    """按未转义的 | 切分单元格。"""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    cells, buf, i = [], [], 0
    while i < len(s):
        ch = s[i]
        if ch == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf.append("|")
            i += 2
            continue
        if ch == "|":
            cells.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    cells.append("".join(buf).strip())
    return cells


def cell_text_len(s: str) -> int:
    """按显示宽度估算：CJK 记 2，其余记 1。"""
    return sum(2 if ord(c) > 0x2E80 else 1 for c in s)


def find_tables(lines):
    tables, i = [], 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|") and i + 1 < len(lines) and SEP_RE.match(lines[i + 1]):
            header = split_row(lines[i])
            rows, j = [], i + 2
            while j < len(lines) and lines[j].lstrip().startswith("|"):
                rows.append(split_row(lines[j]))
                j += 1
            tables.append({"line": i + 1, "header": header, "rows": rows})
            i = j
        else:
            i += 1
    return tables


def _weights(header, rows):
    """每列权重：单元格显示宽度的中位数；表头按 ×1.2 计入。

    表头行同时作为该列的样本参与中位数，避免「表头很长、内容很空」的列被高估。
    """
    ncol = len(header)
    weights = []
    for c in range(ncol):
        head = cell_text_len(header[c]) * 1.2
        vals = [cell_text_len(r[c]) for r in rows if c < len(r) and r[c]]
        sample = vals + [head]
        weights.append(max(statistics.median(sample), 1.0))
    return weights


def allocate(header, rows, total=TOTAL_WIDTH):
    """按权重分配列宽，钳制到 [MIN_COL, MAX_COL]，保证总和等于 total。

    水位法：反复把触顶/触底的列固定，剩余空间按权重分给自由列。
    """
    ncol = len(header)
    if ncol == 0:
        return []
    if ncol * MIN_COL >= total:
        return [max(total // ncol, MIN_COL)] * ncol

    weights = _weights(header, rows)
    widths = [0.0] * ncol
    free = set(range(ncol))
    remaining = float(total)

    while free:
        wsum = sum(weights[i] for i in free)
        if wsum <= 0:
            wsum = float(len(free))
            share = {i: 1.0 for i in free}
        else:
            share = {i: weights[i] / wsum for i in free}

        changed = False
        for i in list(free):
            target = remaining * share[i]
            if target < MIN_COL:
                widths[i] = MIN_COL
                free.discard(i)
                remaining -= MIN_COL
                changed = True
            elif target > MAX_COL:
                widths[i] = MAX_COL
                free.discard(i)
                remaining -= MAX_COL
                changed = True
        if not changed:
            for i in free:
                widths[i] = remaining * share[i]
            break

    # 取整并把误差补给最宽的自由列，保证总和精确等于 total
    result = [round(w) for w in widths]
    diff = total - sum(result)
    if diff:
        idx = max(range(ncol), key=lambda i: result[i])
        result[idx] = min(max(result[idx] + diff, MIN_COL), MAX_COL)
    return result


def analyse(lines):
    problems, ok = [], []
    for t in find_tables(lines):
        header, rows = t["header"], t["rows"]
        ncol = len(header)
        widths = allocate(header, rows)
        issues = []

        if ncol > MAX_COLUMNS:
            issues.append(f"列数 {ncol} 超过 {MAX_COLUMNS}，建议拆成主表 + 明细表")
        if len(rows) > MAX_ROWS:
            issues.append(f"行数 {len(rows)} 超过 {MAX_ROWS}，建议按维度分组或折叠")
        for r_i, r in enumerate(rows):
            if len(r) != ncol:
                issues.append(f"第 {r_i + 1} 行列数 {len(r)} ≠ 表头 {ncol}")
            for c in r:
                if cell_text_len(c) > MAX_CELL_CHARS:
                    issues.append(f"第 {r_i + 1} 行有单元格 {cell_text_len(c)} 宽，建议改列表")
                    break

        item = {
            "line": t["line"],
            "columns": ncol,
            "rows": len(rows),
            "header": header,
            "widths": widths,
            "width_pct": [round(w / TOTAL_WIDTH * 100, 1) for w in widths],
            "issues": issues,
        }
        (problems if issues else ok).append(item)
    return ok, problems


def main() -> int:
    ap = argparse.ArgumentParser(description="计算 Markdown 表格列宽")
    ap.add_argument("--file", default="-", help="输入文件，- 表示 stdin")
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    ap.add_argument("--total", type=int, default=TOTAL_WIDTH, help="总宽，默认 720")
    args = ap.parse_args()

    if args.file == "-":
        text = sys.stdin.read()
    else:
        path = Path(args.file)
        if not path.exists():
            print(f"文件不存在: {args.file}", file=sys.stderr)
            return 2
        text = path.read_text(encoding="utf-8-sig")

    ok, problems = analyse(text.splitlines())

    if args.json:
        print(json.dumps({"tables": ok + problems,
                          "ok": len(ok), "with_issues": len(problems)},
                         ensure_ascii=False, indent=2))
        return 1 if problems else 0

    if not ok and not problems:
        print("未发现表格")
        return 0

    for t in ok + problems:
        print(f"L{t['line']}  {t['columns']} 列 × {t['rows']} 行")
        for h, w, p in zip(t["header"], t["widths"], t["width_pct"]):
            bar = "█" * max(1, round(p / 4))
            print(f"    {h:<14} {w:>4}px  {p:>5}%  {bar}")
        for msg in t["issues"]:
            print(f"    ! {msg}")
        print()

    print(f"合计 {len(ok) + len(problems)} 张表，{len(problems)} 张需处理")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
