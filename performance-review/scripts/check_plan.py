# -*- coding: utf-8 -*-
"""绩效表格机械校验（仅依赖标准库）。

只管机器能判的事：字段齐全、权重合计、区间取值、日期先后、金额相加、评分与进度自洽。
判断类问题（依赖倒置、指标是否合理）留给审查报告，本脚本不下结论。

用法：
    python check_plan.py perf/2027/goals.md       --mode g
    python check_plan.py perf/2027/self-review.md --mode r
    python check_plan.py perf/2027/budget.md      --mode b
    python check_plan.py ... --mode r --strict    # P1 也算失败
    python check_plan.py ... --mode b --json

退出码：0 = 无 P0（或 --strict 下无 P0/P1）；1 = 存在阻断项；2 = 无法解析。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
BASELINE = SKILL / "assets" / "industry-baseline.yaml"

# 兜底禁用词：仅在解析 assets 失败时使用
FALLBACK_BANNED = ["显著", "大幅", "全面", "赋能", "闭环", "抓手", "圆满", "力争", "尽量", "视情况"]

P0, P1, P2 = "P0", "P1", "P2"

# ------------------------------------------------------------------ 列定义
# (规范名, 候识别词) —— 表头含任一候选词即视为该列
COLUMNS = {
    "g": [
        ("序号", ("序号",)), ("标题", ("目标标题", "标题")), ("权重", ("权重",)),
        ("开始", ("开始日期", "开始")), ("结束", ("结束日期", "结束")),
        ("描述", ("目标描述", "描述")), ("指标", ("衡量指标", "衡量标准")),
        ("依据", ("依据",)),
    ],
    "r": [
        ("序号", ("序号",)), ("名称", ("业绩名称", "名称")), ("权重", ("权重",)),
        ("描述", ("业绩描述", "描述")), ("标准", ("衡量标准", "衡量指标")),
        ("进度", ("进度",)), ("成果", ("工作成果", "成果")), ("评分", ("评分", "打分")),
        ("评语", ("评语",)), ("依据", ("依据",)),
    ],
    "b": [
        ("序号", ("序号",)), ("名称", ("业绩名称", "名称")), ("描述", ("业绩描述", "描述")),
        ("物料", ("新增物料", "所需物料")), ("物料费", ("物料费用",)),
        ("人力", ("新增人力", "所需人力")), ("人力费", ("人力费用",)),
        ("依据", ("依据",)),
    ],
}

REQUIRED_NONEMPTY = {
    "g": ("标题", "权重", "开始", "结束", "描述", "指标"),
    "r": ("名称", "权重", "描述", "标准", "进度", "成果", "评分"),
    "b": ("名称", "物料", "物料费", "人力", "人力费"),
}

TIME_MARK = re.compile(r"(Q[1-4]|20\d{2}[-/年]|1[0-2]月|\d+月|季度|年末|月底|前|末)")
DATE_RE = re.compile(r"(20\d{2})[-/.年](\d{1,2})(?:[-/.月](\d{1,2}))?")
Q_RE = re.compile(r"Q([1-4])")
PCT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*%?")
MONEY_RE = re.compile(r"^\**\s*([0-9][0-9,]*(?:\.\d+)?)\s*(?:元|\.00)?\s*\**$")
EMPTY_MARKS = {"", "—", "-", "–", "无", "N/A", "n/a", "TBD"}
# 与「空」区分：待补充是合法的降级交付标记，只提示不阻断，
# 否则「出初稿 + 标注待确认」这条文档承诺的路径会被自己的校验堵死。
PENDING_MARKS = {"待补充", "待确认"}


# ------------------------------------------------------------------ 工具
def utf8_stdio() -> None:
    """Windows 控制台默认 GBK，中文会乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def strip_md(text: str) -> str:
    return text.replace("**", "").replace("`", "").strip()


def is_empty(cell: str) -> bool:
    """真空：没填。待补充不算空，另计。"""
    return strip_md(cell) in EMPTY_MARKS


def is_pending(cell: str) -> bool:
    return strip_md(cell) in PENDING_MARKS


def parse_pct(cell: str) -> float | None:
    m = PCT_RE.search(strip_md(cell))
    if not m:
        return None
    return float(m.group(1))


def parse_money(cell: str) -> float | None:
    """返回金额；'待询价' 等非数值返回 None。"""
    s = strip_md(cell)
    if is_empty(s):
        return None
    m = MONEY_RE.match(s)
    if m:
        return float(m.group(1).replace(",", ""))
    m = re.search(r"([0-9][0-9,]*(?:\.\d+)?)", s)
    return float(m.group(1).replace(",", "")) if m else None


def parse_date(cell: str) -> tuple[int, int, int] | None:
    m = DATE_RE.search(strip_md(cell))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))


def last_time_point(text: str, year: int) -> tuple[int, int, int] | None:
    """取指标文本中最晚的时点，用于和结束日期比对。

    认三种写法：完整日期（YYYY-MM-DD / YYYY年MM月DD日）、季末（Q3 末）、月（2027-11）。
    裸「Q3」没有年份，按目标结束日期的年份补，不猜别的年份。识别不出返回 None。
    """
    points: list[tuple[int, int, int]] = []
    for y, m, d in DATE_RE.findall(text):
        points.append((int(y), int(m), int(d or 1)))
    for q in Q_RE.findall(text):
        points.append((year, int(q) * 3, 31))
    return max(points) if points else None


def load_banned(path: Path) -> list[str]:
    if not path.exists():
        return FALLBACK_BANNED
    words: list[str] = []
    inside = False
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if re.match(r"^banned_words:\s*$", line):
                inside = True
                continue
            if inside:
                if line and not line.startswith((" ", "\t", "#")):
                    break
                words += re.findall(r"[一-龥]{2,}", line.split(":", 1)[-1])
    except OSError:
        return FALLBACK_BANNED
    # 只保留词条，过滤 yaml 键名
    words = [w for w in words if w not in {"empty_adjectives", "buzzwords", "vague_verbs",
                                           "self_praise", "hedging", "note"}]
    return words or FALLBACK_BANNED


# ------------------------------------------------------------------ 解析表格
def read_tables(text: str) -> list[list[list[str]]]:
    """返回所有 markdown 表格，每张表为行列表，单元格已 trim。"""
    tables, cur = [], []
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("|") and line.count("|") >= 2:
            cells = [c.strip() for c in line.strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            cur.append(cells)
        else:
            if cur:
                tables.append(cur)
                cur = []
    if cur:
        tables.append(cur)
    return tables


def map_columns(header: list[str], mode: str) -> dict[str, int]:
    norm = [strip_md(c) for c in header]
    idx: dict[str, int] = {}
    for name, keys in COLUMNS[mode]:
        for i, h in enumerate(norm):
            if i in idx.values():
                continue
            if any(k in h for k in keys):
                idx[name] = i
                break
    return idx


def pick_main_table(tables: list[list[list[str]]], mode: str) -> tuple[list[str], list[list[str]]] | None:
    best = None
    for t in tables:
        if len(t) < 2:
            continue
        idx = map_columns(t[0], mode)
        if len(idx) >= max(4, len(COLUMNS[mode]) - 2):
            if best is None or len(idx) > len(map_columns(best[0], mode)):
                best = t
    return (best[0], best[1:]) if best else None


# ------------------------------------------------------------------ 校验
class Report:
    def __init__(self) -> None:
        self.items: list[dict] = []
        self.notes: list[str] = []

    def add(self, level: str, where: str, issue: str, fix: str) -> None:
        self.items.append({"level": level, "where": where, "issue": issue, "fix": fix})

    def note(self, text: str) -> None:
        self.notes.append(text)

    def count(self, level: str) -> int:
        return sum(1 for i in self.items if i["level"] == level)

    def has_blocker(self, strict: bool) -> bool:
        return self.count(P0) > 0 or (strict and self.count(P1) > 0)


def check_common(rows, idx, mode, rep: Report) -> None:
    pending_cells = 0
    for n, row in enumerate(rows, 1):
        where = f"第{n}行"
        for name in REQUIRED_NONEMPTY[mode]:
            j = idx.get(name)
            if j is None or j >= len(row) or is_empty(row[j]):
                rep.add(P0, where, f"必填字段「{name}」为空", "补写该字段，或写「待补充」并列入 CheckList")
            elif is_pending(row[j]):
                pending_cells += 1
        for j, cell in enumerate(row):
            if "\n" in cell or "<br" in cell.lower():
                rep.add(P0, where, "单元格内含换行 / <br>", "合并为单段，用分号分隔；否则粘贴进系统会错行")
        # 权重
        if "权重" in idx and idx["权重"] < len(row):
            p = parse_pct(row[idx["权重"]])
            if p is None:
                rep.add(P0, where, "权重无法解析为百分数", "改写为 25% 形式")
            elif p < 5:
                rep.add(P1, where, f"权重 {p}% 低于 5%", "并入相近目标，避免重心分散")
            elif p > 40:
                rep.add(P1, where, f"权重 {p}% 高于 40%", "拆分为两条，或在报告中说明理由")
    if pending_cells:
        rep.add(P1, "整体", f"{pending_cells} 处标记为「待补充」",
                "初稿可交付，但提交前须逐项补齐；这些项已进审查报告的 CheckList")


def check_g(rows, idx, rep: Report, banned) -> None:
    total = 0.0
    year_hint = None
    seen_titles = set()
    for n, row in enumerate(rows, 1):
        where = f"第{n}行"
        get = lambda k: row[idx[k]] if k in idx and idx[k] < len(row) else ""
        title, pct = strip_md(get("标题")), parse_pct(get("权重"))
        if pct is not None:
            total += pct
        if title:
            if title in seen_titles:
                rep.add(P0, where, f"目标标题重复「{title}」", "两条合并，或改写标题以区分")
            seen_titles.add(title)
            if not 6 <= len(title) <= 30:
                rep.add(P2, where, f"标题 {len(title)} 字，建议 12–20 字", "补对象与结果，如「EDA 许可统一调度平台上线」")
        for word in banned:
            if word in get("描述") or word in (title or ""):
                rep.add(P1, where, f"出现空词「{word}」", "替换为具体动作、对象与数字")
                break
        desc = strip_md(get("描述"))
        if desc and "不含" not in desc and "不含（" not in desc and "范围" not in desc:
            rep.add(P2, where, "目标描述未写范围边界", "补「不含什么」，验收时不扯皮")
        metric = strip_md(get("指标"))
        if metric and not is_pending(metric):
            if not re.search(r"\d", metric):
                rep.add(P1, where, "衡量指标不含任何数字", "补阈值，或改用交付物 + 评审闸门（见 metric-patterns）")
            if not TIME_MARK.search(metric):
                rep.add(P1, where, "衡量指标缺时点", "补 Q2/Q3/具体日期，否则无法判定是否达成")
            for word in banned:
                if word in metric:
                    rep.add(P1, where, f"衡量指标含空词「{word}」", "换成可核对的阈值")
                    break
        d1, d2 = parse_date(get("开始")), parse_date(get("结束"))
        if d1 and d2 and d1 > d2:
            rep.add(P0, where, "开始日期晚于结束日期", "互换或重设区间")
        # 指标里的时点晚于结束日期 → 目标期内不可能达成，验收时必被问住
        if d2 and metric:
            last = last_time_point(metric, d2[0])
            if last and last > (d2[0], d2[1], d2[2]):
                rep.add(P1, where,
                        f"衡量指标中的时点 {last[0]}-{last[1]:02d} 晚于结束日期 {d2[0]}-{d2[1]:02d}-{d2[2]:02d}",
                        "延长结束日期，或把指标时点收进周期内")
        if d1:
            year_hint = year_hint or d1[0]
        # 依据列写了内容 → 描述/指标应加粗
        basis = get("依据")
        if not is_empty(basis):
            if "**" not in get("描述") and "**" not in get("指标"):
                rep.add(P1, where, "「依据与待确认」有内容，但正文未加粗标注",
                        "把需确认的文字用 **加粗**，便于用户一眼定位")
    if rows and abs(total - 100) > 0.01:
        rep.add(P0, "合计", f"权重合计 {total:g}%，应为 100%", "重算并归一，权重大头留给业务主线")
    if len(rows) < 3:
        rep.add(P1, "整体", f"仅 {len(rows)} 条目标", "少于 3 条易被质疑投入不足，补充或合并")
    if len(rows) > 7:
        rep.add(P1, "整体", f"{len(rows)} 条目标，超过 7 条", "合并同类项，砍掉权重 <5% 的条目")
    if year_hint:
        for n, row in enumerate(rows, 1):
            for key in ("开始", "结束"):
                if key in idx and idx[key] < len(row):
                    d = parse_date(row[idx[key]])
                    if d and d[0] != year_hint:
                        rep.add(P2, f"第{n}行", f"{key}日期 {d[0]} 年与首行 {year_hint} 年不一致",
                                "确认是否跨年度目标；跨年度需在描述中注明本期验收点")


def check_r(rows, idx, rep: Report, banned) -> None:
    total = 0.0
    weighted = 0.0          # 按 0 分计入未填项
    weighted_skip = 0.0     # 忽略未填项
    weight_scored = 0.0
    unscored: list[int] = []
    for n, row in enumerate(rows, 1):
        where = f"第{n}行"
        get = lambda k: row[idx[k]] if k in idx and idx[k] < len(row) else ""
        pct = parse_pct(get("权重"))
        if pct is not None:
            total += pct
        prog = parse_pct(get("进度"))
        score_raw = strip_md(get("评分"))
        score = None
        m = re.match(r"(-?\d+(?:\.\d+)?)", score_raw)
        if m:
            score = float(m.group(1))
        if prog is not None and not 0 <= prog <= 100:
            rep.add(P0, where, f"进度 {prog:g}% 超出 0–100", "改为实际取值或改为 100%")
        if score is not None and not 0 <= score <= 5:
            rep.add(P0, where, f"评分 {score:g} 超出 0–5", "按锚点重新给分")
        if prog is None and not is_empty(get("进度")):
            rep.add(P0, where, "进度无法解析为百分数", "写 70% 形式")
        # 自洽
        if prog is not None and score is not None:
            if prog < 60 and score >= 4.0:
                rep.add(P0, where, f"进度 {prog:g}% 却评 {score:g} 分，不自洽",
                        "补「超额交付其他目标」的证据，否则回落到 3.0–3.6")
            if prog >= 100 and score < 3.0:
                rep.add(P0, where, f"进度 100% 却仅评 {score:g} 分（下限 3.0）",
                        "核对进度是否估高，或补写成果")
            if score >= 4.0 and len(re.findall(r"\d", get("成果"))) < 2:
                rep.add(P1, where, "评分 ≥4.0 但工作成果中可验证数字少于 2 个", "补数量、时点或比率")
        # 加权总分：两种口径都要算，差额来自未填评分项
        if pct is not None:
            if score is None:
                unscored.append(n)                   # 系统按 0 分计入
            else:
                weighted += pct * score
                weighted_skip += pct * score
                weight_scored += pct
        comment = strip_md(get("评语"))
        if comment:
            if not 20 <= len(comment) <= 150:
                rep.add(P2, where, f"评语 {len(comment)} 字，建议 40–90 字", "压到「事实—差距—后续」三句")
            for word in banned:
                if word in comment:
                    rep.add(P1, where, f"评语含空词「{word}」", "替换为具体事实与数字")
                    break
        if prog is not None and prog < 100:
            done = strip_md(get("成果"))
            if not re.search(r"(未|原因|顺延|延后|计划|待|受阻|延期)", done):
                rep.add(P1, where, f"进度 {prog:g}% 未写未完成部分或原因", "补「未达成部分及原因」或后续计划")
    if rows and abs(total - 100) > 0.01:
        rep.add(P0, "合计", f"权重合计 {total:g}%，应为 100%", "核对是否漏抄或错抄年初权重")

    # 未填评分：系统按 0 分计入，一条 10% 权重的空项就能把总评拉低 0.4 分以上
    if unscored:
        rep.add(P0, "评分", f"第 {'、'.join(map(str, unscored))} 行未填评分",
                "系统按 0 分计入加权；未开展的目标也要填低分并写明原因，不要留空")
    if weight_scored > 0:
        score_0 = weighted / 100                                 # 未填按 0 分
        score_skip = weighted_skip / weight_scored                # 忽略未填项
        rep.note(f"加权总分：按 0 分计入未填项 = {score_0:.2f}；忽略未填项 = {score_skip:.2f}")
        if unscored and abs(score_0 - score_skip) >= 0.1:
            rep.note(f"两者相差 {score_0 - score_skip:+.2f}，差额全部来自未填评分的条目")


def check_b(rows, idx, rep: Report, text: str, banned: list[str]) -> None:
    mat_total = 0.0
    hr_total = 0.0
    pending = 0
    for n, row in enumerate(rows, 1):
        where = f"第{n}行"
        get = lambda k: row[idx[k]] if k in idx and idx[k] < len(row) else ""
        for word in banned:
            if word in get("名称") or word in get("描述"):
                rep.add(P1, where, f"出现空词「{word}」", "替换为具体对象与数量")
                break
        for key, name in (("物料", "新增物料"), ("人力", "新增人力")):
            val = strip_md(get(key))
            if val and ("和" in val and "人月" in val and key == "物料"):
                rep.add(P1, where, "物料与人力疑似写在同一格", "分开两列，否则无法分类汇总")
        mat = parse_money(get("物料费"))
        hr = parse_money(get("人力费"))
        mat_cell, hr_cell = strip_md(get("物料费")), strip_md(get("人力费"))
        if "待询价" in mat_cell:
            pending += 1
        elif mat is not None:
            mat_total += mat
        if "待询价" in hr_cell:
            pending += 1
        elif hr is not None:
            hr_total += hr
        amount = (mat or 0) + (hr or 0)
        if amount > 0 and is_empty(get("依据")):
            rep.add(P1, where, "有金额但「依据与待确认」为空", "标注单价来源等级：用户报价 / 联网检索(日期) / 行业量级")
        if re.search(r"[余万]\s*$", mat_cell) or "约" in mat_cell:
            rep.add(P2, where, "金额为模糊表述", "改为整数元，便于核对")
    # 汇总行核对
    def find_summary(label: str) -> float | None:
        for line in text.splitlines():
            s = strip_md(line)
            if s.startswith(label) or (label in s and len(s) < 40):
                m = re.search(r"([0-9][0-9,]*(?:\.\d+)?)", s.split("：", 1)[-1] if "：" in s else s)
                if m:
                    return float(m.group(1).replace(",", ""))
        return None

    if not any(strip_md(l).startswith("存量说明") for l in text.splitlines()):
        rep.add(P1, "汇总", "缺「存量说明」行", "写明哪些资源已含在既有预算、本次不重复申报")
    s_mat, s_hr, s_all = find_summary("物料小计"), find_summary("人力小计"), find_summary("合计")
    if s_mat is None or s_hr is None or s_all is None:
        rep.add(P0, "汇总", "缺少汇总行（物料小计 / 人力小计 / 合计）", "按输出契约补四行汇总")
    else:
        if abs(s_mat - mat_total) > 1:
            rep.add(P0, "汇总", f"物料小计写 {s_mat:,.0f}，逐行相加为 {mat_total:,.0f}", "以逐行相加为准重算")
        if abs(s_hr - hr_total) > 1:
            rep.add(P0, "汇总", f"人力小计写 {s_hr:,.0f}，逐行相加为 {hr_total:,.0f}", "以逐行相加为准重算")
        if abs(s_all - (s_mat + s_hr)) > 1:
            rep.add(P0, "汇总", f"合计写 {s_all:,.0f}，两小计之和为 {s_mat + s_hr:,.0f}", "合计 = 物料小计 + 人力小计")
    if pending:
        rep.add(P2, "汇总", f"{pending} 项为「待询价」", "已从合计中排除，询价后回填并重算")


# ------------------------------------------------------------------ 主流程
# ---------------------------------------------------------------- 总评语与价值观
# 这两块不在表格里，按 H2/### 小节切分后单独校验。找不到该节时不报错——年中自评或
# 用户明说本次只填表格时，允许没有这两块；但一旦写了，就要符合契约。
SUMMARY_HEAD = re.compile(r"^#{2,3}\s*总评语\s*$")
VALUES_HEAD = re.compile(r"^#{2,3}\s*价值观自评\s*$")
VALUE_ITEM = [("担当", "Accountability"), ("创新", "Innovation"),
              ("诚信", "Integrity"), ("合作", "Collaboration")]
BANTER = ("在公司领导的", "回首", "时光荏苒", "转眼", "一年来在领导", "在各位领导")


def split_section(text: str, head: re.Pattern) -> str | None:
    """取某个 H2/H3 小节正文，遇到同级或更高级标题截止。"""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if head.match(line.strip()):
            level = len(line.strip()) - len(line.strip().lstrip("#"))
            body = []
            for nxt in lines[i + 1:]:
                s = nxt.strip()
                if re.match(r"^#{1,6}\s", s) and len(s) - len(s.lstrip("#")) <= level:
                    break
                body.append(nxt)
            return "\n".join(body).strip()
    return None


def check_summary_block(text: str, rows, rep: Report) -> None:
    body = split_section(text, SUMMARY_HEAD)
    if body is None:
        rep.add(P2, "总评语", "未找到「总评语」小节",
                "年末自评需要它；年中或只填表格时可不写，写了就按 150–250 字写")
        return
    n = len(re.sub(r"\s", "", body))
    if not 150 <= n <= 250:
        rep.add(P1, "总评语", f"{n} 字，应为 150–250 字",
                "压到区间内：定调 + 主线战绩 + 短板应对 + 展望")
    for word in BANTER:
        if word in body:
            rep.add(P1, "总评语", f"开头含寒暄「{word}」", "删掉寒暄，直接从事实切入")
            break
    # 数字必须能在表格里找到：取表格外的数字，逐个回表核对
    table_nums: set[str] = set()
    for r in rows:
        table_nums |= {m.replace(",", "") for m in re.findall(r"\d+(?:\.\d+)?", " ".join(r))}
    extra = {m.replace(",", "") for m in re.findall(r"\d+(?:\.\d+)?", body)} - table_nums
    # 年份、季度这类常见序号不算新数据
    extra = {x for x in extra if not re.fullmatch(r"(20\d{2}|[1-4]|0)", x)}
    if extra:
        rep.add(P0, "总评语", "出现表格外的新数字：" + "、".join(sorted(extra)[:6]),
                "总评语只能引用表内已有数据，不能引入新事实")


def check_values_block(text: str, rep: Report) -> None:
    body = split_section(text, VALUES_HEAD)
    if body is None:
        rep.add(P2, "价值观", "未找到「价值观自评」小节", "年末自评需要四个价值观各自的评语与评级")
        return
    subs = re.split(r"^###\s*", body, flags=re.M)
    found: dict[str, str] = {}
    for chunk in subs:
        head, _, rest = chunk.partition("\n")
        for zh, en in VALUE_ITEM:
            if zh in head or en in head:
                found[zh] = rest
    missing = [f"{zh} {en}" for zh, en in VALUE_ITEM if zh not in found]
    if missing:
        rep.add(P0, "价值观", "缺少：" + "、".join(missing), "四条齐全，顺序固定为担当/创新/诚信/合作")
    grades = []
    for zh, rest in found.items():
        where = f"价值观·{zh}"
        cmt = re.search(r"评语：\s*(.+)", rest)
        ev = re.search(r"佐证：\s*(.+)", rest)
        gr = re.search(r"评级：\s*([A-Ca-c])\s*$", rest, re.M)
        bogus = re.search(r"评级：\s*(\S+)", rest)
        text_c = strip_md(cmt.group(1)) if cmt else ""
        if not text_c:
            rep.add(P0, where, "缺「评语」行", "按 60–120 字写具体行为与结果")
        elif not 40 <= len(text_c) <= 160:
            rep.add(P2, where, f"评语 {len(text_c)} 字，应为 60–120 字", "精简或补充到区间内")
        if not ev or is_empty(ev.group(1)):
            rep.add(P1, where, "缺「佐证」行", "写一句能落到业绩表的成果（目标 N —— 事实）")
        if not gr:
            bad = bogus.group(1) if bogus else "（空）"
            rep.add(P0, where, f"评级「{bad}」不合法，只有 A/B/C 三档",
                    "改为 A / B / C 单个字母；无超出常规事实的给 B 并写「常规履职」")
        else:
            grades.append(gr.group(1).upper())
    if len(grades) == 4 and len(set(grades)) == 1:
        only = grades[0]
        tip = ("C 已是下限档，四个全 C 等于全面否定自己；无失分的写 B"
               if only == "C" else "全同等级没有区分度，通常 2 个 A + 2 个 B")
        rep.add(P1, "价值观", f"四条评级全部为 {only}", tip)
    if grades.count("C") >= 3:
        rep.add(P2, "价值观", f"{grades.count('C')} 个维度评为 C",
                "C 等于明确承认失分，核对是否确有其事；只是平淡的写 B")
    # 佐证重复：四条的佐证指向同一条业绩，说明同一个故事讲了四遍。
    # 先按「目标 N」归属分组，同组超过 2 条即重复；没有编号的退回文本相似度。
    evs = {zh: strip_md(m.group(1)) for zh, r in found.items()
           if (m := re.search(r"佐证：\s*(.+)", r))}
    by_goal: dict[str, list[str]] = {}
    for zh, e in evs.items():
        g = re.search(r"目标\s*(\d+)", e)
        if g:
            by_goal.setdefault(g.group(1), []).append(zh)
    for goal, zhs in by_goal.items():
        if len(zhs) > 2:
            rep.add(P1, "价值观", f"{'、'.join(zhs)} 的佐证都指向目标 {goal}",
                    "同一事实最多支撑两个维度；按映射表换角度，用其他业绩的佐证")
    loose = [(zh, re.sub(r"\s", "", e)) for zh, e in evs.items() if not re.search(r"目标\s*\d+", e)]
    for i in range(len(loose)):
        for j in range(i + 1, len(loose)):
            a, b = loose[i][1], loose[j][1]
            common = len(set(a) & set(b)) / max(len(set(a) | set(b)), 1)
            if common > 0.6:
                rep.add(P1, "价值观", f"{loose[i][0]} 与 {loose[j][0]} 的佐证高度相似",
                        "换一个维度的不同事实，不要复述同一件事")


def run(path: Path, mode: str, strict: bool, as_json: bool) -> int:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        print(f"无法读取 {path}: {exc}", file=sys.stderr)
        return 2
    picked = pick_main_table(read_tables(text), mode)
    if not picked:
        print(f"未在 {path.name} 中找到列数匹配的表格（模式 {mode}）。", file=sys.stderr)
        print("期望表头：" + "｜".join(n for n, _ in COLUMNS[mode]), file=sys.stderr)
        return 2
    header, rows = picked
    idx = map_columns(header, mode)
    missing = [n for n, _ in COLUMNS[mode] if n not in idx]
    rep = Report()
    if missing:
        rep.add(P0, "表头", "缺少列：" + "、".join(missing), "按 references/output-contracts.md 补齐列定义")
    rows = [r for r in rows if any(strip_md(c) for c in r)]
    check_common(rows, idx, mode, rep)
    if mode == "g":
        check_g(rows, idx, rep, load_banned(BASELINE))
    elif mode == "r":
        check_r(rows, idx, rep, load_banned(BASELINE))
        check_summary_block(text, rows, rep)      # 总评语
        check_values_block(text, rep)             # 四个价值观自评
    else:
        check_b(rows, idx, rep, text, load_banned(BASELINE))

    result = {
        "file": str(path), "mode": mode, "rows": len(rows),
        "p0": rep.count(P0), "p1": rep.count(P1), "p2": rep.count(P2),
        "items": rep.items, "notes": rep.notes,
    }
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"文件：{path.name}｜模式：{mode}｜目标行：{len(rows)}")
        print(f"P0 阻断 {result['p0']}｜P1 需改 {result['p1']}｜P2 提示 {result['p2']}")
        for lv in (P0, P1, P2):
            block = [i for i in rep.items if i["level"] == lv]
            if not block:
                continue
            print(f"\n[{lv}]")
            for i, it in enumerate(block, 1):
                print(f"  {i}. {it['where']}：{it['issue']}")
                print(f"     → {it['fix']}")
        if rep.notes:
            print("\n[计算]")
            for line in rep.notes:
                print(f"  · {line}")
        if not rep.items:
            print("\n未发现问题。")
        print("\n结论：" + ("不可交付，先修 P0" if rep.has_blocker(strict) else "可交付"))
    return 1 if rep.has_blocker(strict) else 0


def main() -> int:
    utf8_stdio()
    ap = argparse.ArgumentParser(description="绩效表格机械校验")
    ap.add_argument("file", type=Path)
    ap.add_argument("--mode", choices=["g", "r", "b"], required=True)
    ap.add_argument("--strict", action="store_true", help="P1 也视为失败")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    return run(a.file, a.mode, a.strict, a.json)


if __name__ == "__main__":
    sys.exit(main())
