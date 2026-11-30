# -*- coding: utf-8 -*-
"""从 PDF / DOCX 抽取文本（支撑绩效目标文件解析）。

由 Python 实现，不是 PDF 解析器：优先取文本层，无文本层的页如实报告，
交给宿主模型读图或让用户提供可选中文字的版本。不做 OCR、不猜字。

两类文本层缺陷会被检出：
  · CID 数字错位——部分中文字体的 ToUnicode 表把 0-9 映射到一段连续汉字码位
    （典型 U+6F4F 起），10 个字符全在 +0x6F4F 偏移上时可精确还原；
  · DLP 打码——若文本层里出现 __DLP_XXX__ 形式的占位符，说明该文件已被网关替换过
    敏感词，长度与原文不符、不可还原，只能请用户提供未打码版本。

一个容易误判的点：企业 DLP 常在**命令行/工具输出显示层**替换域名、邮箱、手机号，
文件本身的文本层仍是原文。判断方法是看字符码位（真实文本里 grep 不到 "DLP"、
下划线计数为 0 就说明是显示层过滤）。因此报告给用户的信息应以文本层为准，
但**不要把看到的占位符当成文件内容去推断或拼凑原文**。

用法：
    python pdf_text.py 目标.pdf --probe                 # 每页字符数 + 缺陷检查
    python pdf_text.py 目标.pdf --pages 1-6             # 打印指定页（自动还原 CID 数字）
    python pdf_text.py 目标.pdf --md out.md             # 输出带页标记的 Markdown
    python pdf_text.py 目标.docx --md out.md
    python pdf_text.py 目标.pdf --raw                   # 不还原，便于排查

退出码：0 成功；2 缺依赖或读取失败；3 所选页全无文本层（提示改用读图）。
"""

from __future__ import annotations

import argparse
import collections
import re
import sys
from pathlib import Path

MIN_TEXT_CHARS = 20          # 单页少于此值视为无有效文本层
CID_WINDOW = 10              # CID 数字占一段连续 10 个码位，起点不写死、按结构探测
DLP_RE = re.compile(r"__[A-Z0-9]{1,8}(?:_[A-Z0-9]{1,8})*__")


def utf8_stdio() -> None:
    """Windows 控制台默认 GBK，中文会乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def require(mod: str, pkg: str) -> object:
    try:
        return __import__(mod)
    except ImportError:
        print(f"缺少依赖 {pkg}。安装：", file=sys.stderr)
        print(f"  python -m venv .venv-doc", file=sys.stderr)
        print(f"  .venv-doc/Scripts/python.exe -m pip install {pkg}   # POSIX: .venv-doc/bin/python", file=sys.stderr)
        print("或改用宿主模型直接读取 PDF（Read 支持按页读取）。", file=sys.stderr)
        raise SystemExit(2)


def parse_pages(spec: str | None, total: int) -> list[int]:
    if not spec:
        return list(range(total))
    out: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out += [p - 1 for p in range(int(a), int(b) + 1)]
        elif part:
            out.append(int(part) - 1)
    return [p for p in out if 0 <= p < total]


def detect_cid_digits(text: str) -> tuple[int, int] | None:
    """找出被错映射成汉字的数字段，返回 (起始码位, 命中数)。

    判据：把文中落在中文区且成簇的字符按码位切窗，若连续 10 个码位
    （偏移 0-9）同时出现，且它们合计占比 ≥ 全部汉字的 3%，判为 CID 数字。
    只用「10 个连续码位」这一结构条件，不依赖具体字体名。
    """
    cjk = [ch for ch in text if 0x3400 <= ord(ch) <= 0x9FFF]
    if len(cjk) < 50:
        return None
    counts = collections.Counter(ord(ch) for ch in cjk)
    for base in range(0x3400, 0x9FFF - CID_WINDOW):
        hits = sum(counts.get(base + i, 0) for i in range(CID_WINDOW))
        if hits < 20 or hits / len(cjk) < 0.03:
            continue
        # 窗口内每个码位都要出现，且窗口外两侧不应连续——避免命中真实高频汉字连段
        if all(counts.get(base + i, 0) > 0 for i in range(CID_WINDOW)):
            prev_hit = counts.get(base - 1, 0) > 0
            next_hit = counts.get(base + CID_WINDOW, 0) > 0
            if not prev_hit and not next_hit:
                return base, hits
    return None


def repair_cid_digits(text: str, base: int) -> str:
    table = {base + i: str(i) for i in range(CID_WINDOW)}
    return text.translate(table)


def detect_dlp(text: str) -> collections.Counter:
    return collections.Counter(DLP_RE.findall(text))


def report_defects(text: str, cid: tuple[int, int] | None,
                   dlp: collections.Counter, sample: str = "") -> None:
    if cid:
        print(f"⚠ CID 数字错位：U+{cid[0]:04X}–U+{cid[0] + CID_WINDOW - 1:04X}，"
              f"{cid[1]} 处，已精确还原为 0-9。")
        if sample:
            print(f"  核对样例：「…{sample.strip()}…」")
    if dlp:
        total = sum(dlp.values())
        print(f"⚠ DLP 打码：{total} 处敏感词被替换为占位符（如 {dlp.most_common(1)[0][0]}），"
              f"长度与原文不符，不可还原。")
        print("  该版本已丢失原文，请用户提供未打码版本；不要用占位符拼凑域名或人名。")


def pdf_pages(path: Path) -> list[str]:
    try:
        fitz = require("pymupdf", "pymupdf")      # 新版本包名；fitz 别名会告警
    except SystemExit:
        fitz = require("fitz", "pymupdf")         # 旧版本只有 fitz
    doc = fitz.open(path)
    try:
        if doc.needs_pass:
            print(f"PDF 已加密，无法读取：{path.name}。请导出去密版后重试。", file=sys.stderr)
            raise SystemExit(2)
        return [page.get_text("text") or "" for page in doc]
    finally:
        doc.close()


def docx_pages(path: Path) -> list[str]:
    docx = require("docx", "python-docx")
    doc = docx.Document(str(path))
    chunks: list[str] = []
    for block in doc.element.body.iterchildren():
        tag = block.tag.rsplit("}", 1)[-1]
        if tag == "p":
            text = "".join(n.text or "" for n in block.iter() if n.tag.endswith("}t"))
            chunks.append(text)
        elif tag == "tbl":
            for row in block.iter():
                if row.tag.rsplit("}", 1)[-1] != "tr":
                    continue
                cells = []
                for cell in row.iter():
                    if cell.tag.rsplit("}", 1)[-1] == "tc":
                        cells.append("".join(n.text or "" for n in cell.iter()
                                             if n.tag.endswith("}t")).strip())
                if cells:
                    chunks.append("| " + " | ".join(cells) + " |")
    # docx 无页概念，按 40 行分块，便于人工定位
    return ["\n".join(chunks[i:i + 40]) for i in range(0, len(chunks), 40)]


def main() -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description="抽取绩效目标文件的文本")
    ap.add_argument("file", type=Path)
    ap.add_argument("--pages", help="页范围，如 1-6 或 1,3,5")
    ap.add_argument("--probe", action="store_true", help="只报告每页字符数与文本层缺陷")
    ap.add_argument("--md", type=Path, help="输出到 Markdown 文件")
    ap.add_argument("--raw", action="store_true", help="不还原 CID 数字，输出原始文本")
    a = ap.parse_args()

    if not a.file.exists():
        print(f"文件不存在：{a.file}", file=sys.stderr)
        return 2
    ext = a.file.suffix.lower()
    if ext == ".pdf":
        pages = pdf_pages(a.file)
    elif ext == ".docx":
        pages = docx_pages(a.file)
    else:
        print(f"不支持 {ext}。请提供 PDF / DOCX，或粘贴文字。", file=sys.stderr)
        return 2

    full = "\n".join(pages)
    cid = detect_cid_digits(full)
    dlp = detect_dlp(full)
    if cid:
        # 先在完整文本上摘录一段还原样例，供用户核对
        pos = next(i for i, ch in enumerate(full) if ord(ch) == cid[0])
        probe = full[max(0, pos - 12): pos + 24]
        samples = repair_cid_digits(probe, cid[0])
    if cid and not a.raw:
        pages = [repair_cid_digits(p, cid[0]) for p in pages]

    counts = [len(p.strip()) for p in pages]
    if a.probe:
        print(f"{a.file.name}｜{len(pages)} 页/块")
        empty = [i + 1 for i, c in enumerate(counts) if c < MIN_TEXT_CHARS]
        for i, c in enumerate(counts, 1):
            print(f"  {i:>3}  {c:>6} 字符  {'无文本层' if c < MIN_TEXT_CHARS else ''}")
        if empty:
            print(f"\n无文本层：{empty}。这些页请用宿主模型读图，或请用户提供可选中文字的版本。")
        report_defects(full, cid, dlp, samples if cid else "")
        if not cid and not dlp and not empty:
            print("文本层完整，可直接抽取。")
        return 0

    sel = parse_pages(a.pages, len(pages))
    body = []
    for i in sel:
        text = pages[i].strip()
        body.append(f"<!-- p{i + 1} -->\n## 第 {i + 1} 页\n\n{text or '[无文本层]'}")
    out = "\n\n".join(body)

    # 缺陷摘要走 stderr，不污染写进 md 的正文
    if cid or dlp:
        report_defects(full, cid, dlp, samples if cid else "")

    blank = sum(counts[i] for i in sel) < MIN_TEXT_CHARS * max(1, len(sel))
    if blank:
        print("所选页面基本无文本层，可能是扫描件。建议用宿主模型读图。", file=sys.stderr)

    if a.md:
        a.md.parent.mkdir(parents=True, exist_ok=True)
        a.md.write_text(f"# {a.file.stem}\n\n{out}\n", encoding="utf-8")
        print(f"已写入 {a.md}")
    else:
        print(out)
    return 3 if blank else 0


if __name__ == "__main__":
    sys.exit(main())
