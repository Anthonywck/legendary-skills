#!/usr/bin/env python3
"""扫描源路径，产出待转制文件清单。

用法:
    python scan_source.py <path> [--limit N]

产出（stdout，JSON）:
    {
      "input": "<原样回显>",
      "kind": "dir" | "file" | "url",
      "files": [{"path", "rel", "ext", "size", "sha1", "state"}],
      "ignored": [{"path", "reason"}],
      "counts": {"total": N, "supported": N, "ignored": N},
      "batch_plan": {"batches": N, "size": N}
    }

state 取值:
    ok / needs_ocr / corrupt / encoding_error / unsupported

只读：不修改、不移动任何源文件。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

# 受支持的扩展名 -> 解析器提示
SUPPORTED = {
    ".md": "text", ".markdown": "text",
    ".txt": "text", ".log": "text",
    ".docx": "python-docx", ".doc": "olefile",
    ".pdf": "pymupdf",
    ".pptx": "python-pptx",
    ".xlsx": "openpyxl", ".csv": "csv", ".tsv": "csv",
    ".png": "ocr", ".jpg": "ocr", ".jpeg": "ocr",
    ".bmp": "ocr", ".tif": "ocr", ".tiff": "ocr", ".webp": "ocr",
}

# 显式忽略：登记为「有意忽略」，不是遗漏
IGNORED_EXT = {
    ".zip": "archive-ignored", ".rar": "archive-ignored", ".7z": "archive-ignored",
}

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".idea", ".vscode"}
SKIP_DIR_PREFIX = (".venv", "venv")
SKIP_FILE_PREFIX = ("~$", ".~")

BATCH_SIZE = 50


def sha1_of(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def classify_state(path: Path, ext: str) -> str:
    try:
        size = path.stat().st_size
    except OSError:
        return "corrupt"
    if size == 0:
        return "corrupt"
    if ext in (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"):
        return "needs_ocr"
    return "ok"


def iter_files(root: Path):
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS or part.startswith(SKIP_DIR_PREFIX)
               for part in p.relative_to(root).parts[:-1]):
            continue
        if p.name.startswith(SKIP_FILE_PREFIX):
            continue
        yield p


def scan(target: Path):
    files, ignored = [], []

    candidates = iter_files(target) if target.is_dir() else [target]
    for p in candidates:
        ext = p.suffix.lower()
        try:
            rel = str(p.relative_to(target)) if target.is_dir() else p.name
        except ValueError:
            rel = p.name

        if ext in IGNORED_EXT:
            ignored.append({"path": str(p), "reason": IGNORED_EXT[ext]})
            continue
        if ext not in SUPPORTED:
            ignored.append({"path": str(p), "reason": "unsupported"})
            continue

        try:
            size = p.stat().st_size
        except OSError:
            ignored.append({"path": str(p), "reason": "unreadable"})
            continue

        files.append({
            "path": str(p),
            "rel": rel,
            "ext": ext,
            "size": size,
            "sha1": sha1_of(p),
            "state": classify_state(p, ext),
            "parser": SUPPORTED[ext],
        })

    return files, ignored


def main() -> int:
    ap = argparse.ArgumentParser(description="扫描源路径，产出待转制清单")
    ap.add_argument("path", help="文件夹路径、文件路径，或 URL")
    ap.add_argument("--limit", type=int, default=None,
                    help="只取前 N 个文件（试跑用）")
    args = ap.parse_args()

    raw = args.path
    if raw.startswith(("http://", "https://")):
        print(json.dumps({
            "input": raw, "kind": "url",
            "files": [], "ignored": [],
            "counts": {"total": 0, "supported": 0, "ignored": 0},
            "note": "URL 走 MCP 读取，不经脚本扫描",
        }, ensure_ascii=False, indent=2))
        return 0

    target = Path(raw).expanduser()
    if not target.exists():
        print(json.dumps({
            "input": raw, "kind": "missing", "error": f"路径不存在: {target}",
            "files": [], "ignored": [],
            "counts": {"total": 0, "supported": 0, "ignored": 0},
        }, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1

    files, ignored = scan(target)
    if args.limit is not None:
        files = files[:args.limit]

    n = len(files)
    batches = (n + BATCH_SIZE - 1) // BATCH_SIZE if n else 0

    print(json.dumps({
        "input": raw,
        "kind": "dir" if target.is_dir() else "file",
        "files": files,
        "ignored": ignored,
        "counts": {"total": n + len(ignored), "supported": n, "ignored": len(ignored)},
        "batch_plan": {"batches": batches, "size": BATCH_SIZE},
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
