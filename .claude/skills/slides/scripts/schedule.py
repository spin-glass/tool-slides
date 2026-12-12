"""週単位の線表（工程表）を、qmd に書いたテキストから描く。日程は本人が qmd の上で直せる。

    import schedule
    _ = schedule.draw(\"\"\"
    年   2030
    期間 4/1-6/24                  # 先頭の週の月曜〜最後の週の月曜。1列が1週
    列名 6/24=7月                  # 列の見出しを差し替える（任意）
    線   4/10 今日                 # 縦の破線（その日の0時の位置）と下の文字。何行でも
    [画面]                         # 区切りの見出し
    Must    4/1-4/12     画面の設計
    Should  4/22-5/24    一覧の絞り込み
    [公開]
    Must    6/24         公開する     # 日付1つは、その週いっぱい
    Should  6/3-         説明の動画   # 終わりを書かないと、時期を決めない薄い棒になる
    \"\"\")

期間の読み方:
- `A-B` の B はその日を含む。B が金曜なら週末まで伸ばして週の列を埋める。ただし、その週末の間に `線` があれば線で止める
- 日付1つは、その日を含む週（月〜日）いっぱい
- `A-` は A から右端へ、薄くなっていく棒（時期を決めず、空いたら進める）
- 月が `期間` の始まりより小さい日付は翌年とみなす（年をまたぐ線表）
- 区分は Must（青）と Should（橙）。棒と名前の文字を同じ色で塗る
- 区切りは空白（全角の空白も可）。`#` から行末は注釈
- 誤りは ScheduleError で何行目かを言う
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

import matplotlib.pyplot as plt

import figs

KINDS = {"Must": figs.BLUE, "Should": figs.ORANGE}
HEAD_KEYS = ("年", "期間", "列名", "線")
FADE_STEPS = 12
FADE_ALPHA = 0.55
TICK_SIZE = 15
ROW_HEIGHT_IN = 0.4


@dataclass
class Row:
    name: str
    kind: str | None = None          # None は区切りの見出し
    start: float = 0.0               # 週の単位（先頭の週の月曜が0）
    length: float = 0.0
    fade: bool = False               # 終わりを決めない棒


@dataclass
class Plan:
    weeks: list[str]
    lines: list[tuple[float, str]]
    rows: list[Row]


class ScheduleError(ValueError):
    pass


def _date(s: str, year: int, first_month: int, ln: int) -> date:
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})", s.strip())
    if not m:
        raise ScheduleError(f"{ln}行目: 日付は M/D で書く: {s!r}")
    mo, d = int(m.group(1)), int(m.group(2))
    try:
        return date(year + (1 if mo < first_month else 0), mo, d)
    except ValueError as e:
        raise ScheduleError(f"{ln}行目: 無い日付: {s!r}") from e


def parse(text: str, year: int | None = None) -> Plan:
    lines = [(i + 1, re.sub(r"\s+#.*$", "", raw).strip()) for i, raw in enumerate(text.splitlines())]
    lines = [(i, l) for i, l in lines if l and not l.startswith("#")]

    head: dict[str, list[tuple[int, str]]] = {}
    body: list[tuple[int, str]] = []
    for ln, l in lines:
        parts = l.split(maxsplit=1)   # str.split() は全角の空白でも区切る
        key = parts[0]
        if key in HEAD_KEYS:
            if body:
                raise ScheduleError(f"{ln}行目: `{key}` は行より前に書く")
            if len(parts) < 2:
                raise ScheduleError(f"{ln}行目: `{key}` の値が無い")
            head.setdefault(key, []).append((ln, parts[1].strip()))
        else:
            body.append((ln, l))

    if "年" in head:
        ln, v = head["年"][0]
        if not re.fullmatch(r"\d{4}", v):
            raise ScheduleError(f"{ln}行目: 年は4桁の数字: {v!r}")
        year = int(v)
    if year is None:
        raise ScheduleError("`年 2030` の行か year= が要る")
    if "期間" not in head:
        raise ScheduleError("`期間 4/1-6/24`（先頭と最後の週の月曜）の行が要る")
    ln, span = head["期間"][0]
    a, sep, b = span.partition("-")
    m = re.fullmatch(r"\s*(\d{1,2})/\d{1,2}\s*", a)
    if not sep or not m:
        raise ScheduleError(f"{ln}行目: 期間は `M/D-M/D`（先頭と最後の週の月曜）: {span!r}")
    first_month = int(m.group(1))
    w0, wl = _date(a, year, first_month, ln), _date(b, year, first_month, ln)
    if w0.weekday() != 0 or wl.weekday() != 0 or wl < w0:
        raise ScheduleError(f"{ln}行目: 期間は月曜から月曜まで: {span!r}")

    def x(d: date) -> float:
        return (d - w0).days / 7

    n_weeks = (wl - w0).days // 7 + 1
    weeks = [f"{(w0 + timedelta(weeks=i)).month}/{(w0 + timedelta(weeks=i)).day}" for i in range(n_weeks)]
    for ln, v in head.get("列名", []):
        for pair in v.split():
            k, _, label = pair.partition("=")
            if k not in weeks or not label:
                raise ScheduleError(f"{ln}行目: 列名は `M/D=見出し`（M/D は期間の中の月曜）: {pair!r}")
            weeks[weeks.index(k)] = label

    vlines = []
    for ln, v in head.get("線", []):
        parts = v.split(maxsplit=1)
        xv = x(_date(parts[0], year, first_month, ln))
        if not 0 <= xv <= n_weeks:
            raise ScheduleError(f"{ln}行目: 線の日付が期間の外: {parts[0]!r}")
        vlines.append((xv, parts[1].strip() if len(parts) > 1 else ""))

    rows: list[Row] = []
    for ln, l in body:
        if l.startswith("[") and l.endswith("]"):
            rows.append(Row(l[1:-1].strip()))
            continue
        parts = l.split(maxsplit=2)
        if len(parts) < 3:
            raise ScheduleError(f"{ln}行目: `区分 期間 名前` の3つを書く: {l!r}")
        kind, per, name = parts
        if kind not in KINDS:
            raise ScheduleError(f"{ln}行目: 区分は {'・'.join(KINDS)}: {kind!r}")
        if per.endswith("-"):
            s = x(_date(per[:-1], year, first_month, ln))
            if not 0 <= s < n_weeks:
                raise ScheduleError(f"{ln}行目: 期間の外から始まる: {per!r}")
            rows.append(Row(name, kind, s, n_weeks - s, fade=True))
            continue
        if "-" in per:
            sa, _, sb = per.partition("-")
            s, e = _date(sa, year, first_month, ln), _date(sb, year, first_month, ln)
            if e < s:
                raise ScheduleError(f"{ln}行目: 終わりが始まりより前: {per!r}")
            end = e + timedelta(days=1)
            if e.weekday() == 4:   # 金曜で終わる棒は週末まで伸ばす。線があれば線で止める
                stop = [v for v, _ in vlines if x(end) <= v <= x(e + timedelta(days=3))]
                end_x = min(stop) if stop else x(e + timedelta(days=3))
            else:
                end_x = x(end)
            start_x = x(s)
        else:
            d = _date(per, year, first_month, ln)
            start_x = x(d - timedelta(days=d.weekday()))
            end_x = start_x + 1
        if start_x < 0 or end_x > n_weeks:
            raise ScheduleError(f"{ln}行目: 期間の外にはみ出す: {per!r}")
        rows.append(Row(name, kind, start_x, end_x - start_x))
    if not rows:
        raise ScheduleError("行が1つも無い")
    return Plan(weeks, vlines, rows)


def draw(text: str, year: int | None = None, ax=None):
    """テキストを読んで線表を描く。返り値は ax。ax を渡せば、その ax に描く。"""
    plan = parse(text, year)
    rows, n = plan.rows, len(plan.rows)
    if ax is None:
        _, ax = plt.subplots(figsize=(13.3, ROW_HEIGHT_IN * n + 0.8))
    stages = [(r.name, r.start, 0 if r.fade else r.length, KINDS.get(r.kind, figs.BLUE)) for r in rows]
    figs.timeline(stages, plan.weeks, ax=ax)

    ax.set_xticks([i + 0.5 for i in range(len(plan.weeks))], plan.weeks, ha="center", color=figs.INK,
                  fontsize=TICK_SIZE)
    for xv, label in plan.lines:
        ax.axvline(xv, color=figs.INK, lw=1.5, ls="--")
        ax.text(xv, -n + 0.2, label, ha="left" if xv < 2 else "center", va="top", color=figs.INK,
                fontsize=TICK_SIZE)
    for i, (r, t) in enumerate(zip(rows, ax.get_yticklabels())):
        if r.kind is None:
            t.set_fontweight("bold")
            t.set_color(figs.INK)
            if i:
                ax.axhline(-i + 0.5, color=figs.LINE, lw=1)
            continue
        t.set_color(KINDS[r.kind])
        if r.fade:
            w = r.length / FADE_STEPS
            for j in range(FADE_STEPS):
                ax.broken_barh([(r.start + j * w, w)], (-i - 0.3, 0.6), color=KINDS[r.kind],
                               alpha=FADE_ALPHA * (1 - j / FADE_STEPS), lw=0)
    ax.figure.tight_layout()   # plt.tight_layout() だと、ax を渡したときに別の図に効く
    return ax
