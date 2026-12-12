"""システムの構成図（クラウドのプロダクト・プロジェクトの枠・データの流れ）を、qmd に書いたテキストから描く。

    #| fig-alt: "利用者の要求を Cloud Run の API が受けて Cloud SQL に書く。夜の集計は Cloud Scheduler が起動し、BigQuery に書く（未作成）。"
    import archfig
    _ = archfig.draw(\"\"\"
    列間 0.6 0.45 1.1
    凡例 橙の点線＝まだ無いもの（ラベルに理由）
    枠 prd 1-3,0-1  example-prod
    箱 usr 0,0      -                利用者｜ブラウザ
    箱 api 1,0      cloud-run        Cloud Run｜API
    箱 db  2,0      cloud-sql        Cloud SQL｜注文
    箱 sch 1,1      developer-tools  Cloud／Scheduler｜夜に起動
    箱 job 2,1      cloud-run        Cloud Run｜集計の処理
    箱 bq  3,0-1    bigquery         BigQuery｜集計の結果   [未作成]
    矢印 usr > api
    矢印 api > db
    矢印 sch > job
    矢印 job > bq   書き込み
    \"\"\", icons="icons")

1行に1つ。`#` から後ろは注釈。
- `箱 名 列,行 アイコン 名前｜説明｜説明 [ラベル]`: 列・行は0から数え、`1-2` で2つにまたがる。アイコンは
  `python3 archfig.py list` のキーか `-`（アイコン無し）。名前の `／` で改行する。アイコンの箱は、名前の先頭に
  プロダクト名を書く（アイコンがプロダクトと合わなければ止める）
- `枠 名 列,行 見出し [ラベル]`: プロジェクト・環境の囲み。`[青]` は線を引かずに薄い青の地で塗る。`[灰]` の枠の中の箱は灰
- `矢印 名 > 名 文字 [指定]`: `>` は右の箱へ、`<` は左の箱へ、`<>` は両向き。文字は省略できる
- ラベルと指定: `灰`＝今の仕組み（灰の地）、`点線`＝まだ無い・確認していない（橙の点線）。箱と枠のそれ以外の `[…]` は
  橙のラベル（点線も付く。「未作成」「未確認」など理由を書く）。矢印に付けられる指定は `灰`・`点線` だけ
- 頭の行: `幅`（図の幅、インチ。既定13.3）・`列幅`（列の幅の比）・`列間`・`行高`・`行間`（1つか、列・行ごと）・
  `凡例`（何行でも）・`凡例の位置 列,行`（空いたマスに置く。既定は図の下）・`表示の幅`（インチ。`幅` で組んだ図を、
  文字ごとこの幅に縮めて出す）

描けない構成（重なる箱、ほかの箱を横切る矢印、収まらない文字、合わないアイコンなど）は ArchError で止める。
止めたら qmd のテキストを修正する。

アイコン（Google Cloud の公式アイコン）はリポジトリに入れない:
    python3 archfig.py fetch --out <空のフォルダ>                   # 公式の zip と対応表の PDF を取る（中のスクリプトは実行しない）
    python3 archfig.py copy --from <fetch したフォルダ> --to <デッキ>/icons cloud-run cloud-sql
    python3 archfig.py list                                         # キーと、プロダクト名からキーへの対応
"""

from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from matplotlib.path import Path as MPath
from matplotlib.transforms import Bbox

import figs
from imgfig import BG, BLUE, INK, LINE, MUTED, ORANGE

WIDTH_IN = 13.3       # 図の幅の既定
MARGIN = 0.08         # 図の外側の余白
SIZE = 16             # 文字の大きさ（pt）。幅13.3インチの図でスライド上約20px
LINE_H = 1.2          # 行の高さ（文字の大きさの倍）
ICON_IN, ICON_GAP = 0.42, 0.09
PAD, VPAD = 0.1, 0.07
ZPAD, ZHEAD = 0.07, 0.36
COL_GAP, ROW_H, ROW_GAP = 0.45, 0.9, 0.1
ARROW = "#57606a"
ZONE_BLUE = "#e8f0fa"  # [青] の枠の地。白の箱とも灰の箱とも見分けられる薄い青
DASH = (0, (4, 3))


class ArchError(ValueError):
    pass


@dataclass
class Item:
    id: str
    cols: tuple[int, int]
    rows: tuple[int, int]
    title: str
    line: int
    icon: str | None = None
    subs: list[str] = field(default_factory=list)
    gray: bool = False
    dashed: bool = False
    badge: str | None = None
    blue: bool = False    # 枠だけ: 薄い青の地（[青]）


@dataclass
class Edge:
    a: str
    b: str
    both: bool
    label: str
    gray: bool
    dashed: bool
    line: int


@dataclass
class Diagram:
    width: float
    col_w: list[float]
    col_gap: list[float]
    row_h: list[float]
    row_gap: list[float]
    legend: list[str]
    zones: list[Item]
    boxes: list[Item]
    edges: list[Edge]
    legend_at: tuple[int, int] | None = None
    shown: float | None = None    # 表示の幅


@dataclass
class Layout:
    width: float
    height: float
    rects: dict[str, tuple[float, float, float, float]]
    legend: tuple[float, float, float, float]


PAGE = "https://cloud.google.com/icons"
URLS = {
    "core-products-icons.zip": "https://services.google.com/fh/files/misc/core-products-icons.zip",
    "category-icons.zip": "https://services.google.com/fh/files/misc/category-icons.zip",
    "google-cloud-product-icons.pdf": "https://services.google.com/fh/files/misc/google-cloud-product-icons.pdf",
}
NOTICE = """\
使う条件（<確認した日> に確認した）
- 用途: 公式のページ（https://cloud.google.com/icons）は「図、技術ドキュメントなど」に使うアイコンとして配っている
- zip・PDF に使用許諾の文書は無い。ページの下に Google 利用規約（https://policies.google.com/terms）と
  Google Cloud のプロダクトの規約（https://cloud.google.com/product-terms）へのリンクがある
- ブランドの指針（https://about.google/brand-resource-center/brand-elements/#product-icons）: 形と色を変えない。
  何のアイコンか分かる情報を添える。新しいアイコンを使う（旧アイコンの zip は使わない）。
  自分の作品に使うときは Partner Marketing Hub で許可を申請する、とある
- このため: 社内の資料に、プロダクト名を添えて、変えずに使う。社外に出す資料に使う前は、許可の要否を確認する。
  一式を公開のリポジトリに置かない（デッキの icons/ に、使うものだけを置く）
"""

# zip のフォルダ名。主要プロダクトは固有のアイコン（core-products-icons.zip の Unique Icons）、
# それ以外のプロダクトは分類のアイコン（category-icons.zip の Category Icons）を使う
UNIQUE = ("AI Hypercomputer", "AlloyDB", "Anthos", "Apigee", "BigQuery", "Cloud Run", "Cloud SQL", "Cloud Spanner",
          "Cloud Storage", "Compute Engine", "Distributed Cloud", "GKE", "Hyperdisk", "Looker", "Mandiant",
          "Security Command Center", "Security Operations", "Threat Intelligence", "Vertex AI")
CATEGORY = ("Agents", "AI _ Machine Learning", "Business Intelligence", "Collaboration", "Compute", "Containers",
            "Data Analytics", "Databases", "DevOps", "Developer Tools", "Hybrid & Multicloud", "Integration Services",
            "Management Tools", "Maps & Geospatial", "Marketplace", "Media Services", "Migration", "Mixed Reality",
            "Networking", "Observability", "Operations", "Security Identity", "Serverless Computing", "Storage",
            "Web & Mobile", "Web3")


def slug(dirname: str) -> str:
    """zip のフォルダ名からキーを作る（"AI _ Machine Learning" → ai-machine-learning）。"""
    return "-".join(re.sub(r"[&_]", " ", dirname).lower().split())


CATALOG = {slug(d): ("unique", d) for d in UNIQUE} | {slug(d): ("category", d) for d in CATEGORY}

# プロダクト名 → アイコンのキー。分類のアイコンは google-cloud-product-icons.pdf の頁の対応表から
PRODUCTS = {name: slug(name) for name in UNIQUE} | {
    "Spanner": "cloud-spanner", "Google Kubernetes Engine": "gke",
    "Vertex AI": "vertex-ai",                                          # Pipelines・Model Registry・Experiments・Datasets も
    "Batch": "compute", "VMware Engine": "compute",                    # p11
    "Knative": "containers",                                           # p12
    "Pub/Sub": "data-analytics", "Dataflow": "data-analytics", "Dataproc": "data-analytics",
    "Cloud Composer": "data-analytics", "Dataplex": "data-analytics", "Data Catalog": "data-analytics",  # p13
    "Bigtable": "databases", "Firestore": "databases", "Memorystore": "databases",                      # p14
    "Cloud Scheduler": "developer-tools", "Cloud Tasks": "developer-tools", "Cloud Shell": "developer-tools",
    "Cloud Code": "developer-tools", "Cloud Workstations": "developer-tools",                            # p15
    "Artifact Registry": "devops", "Cloud Build": "devops", "Cloud Deploy": "devops",
    "Container Registry": "devops",                                                                      # p16
    "Eventarc": "integration-services", "Workflows": "integration-services", "API Gateway": "integration-services",
    "Cloud CDN": "networking", "Cloud NAT": "networking", "Cloud DNS": "networking", "VPC": "networking",
    "Cloud Load Balancing": "networking",                                                                # p25
    "Cloud Logging": "observability", "Cloud Monitoring": "observability", "Cloud Trace": "observability",
    "Error Reporting": "observability",                                                                  # p26
    "Backup and DR": "operations",                                                                       # p27
    "IAM": "security-identity", "Secret Manager": "security-identity", "Cloud KMS": "security-identity",
    "Workload Identity Federation": "security-identity", "Identity-Aware Proxy": "security-identity",  # p28
    "Cloud Functions": "serverless-computing", "Cloud Run functions": "serverless-computing",
    "App Engine": "serverless-computing",                                                                # p29
    "Filestore": "storage", "Persistent Disk": "storage", "Storage Transfer Service": "storage",         # p30
}

# 分類のアイコンと、そのプロダクトの一覧がある google-cloud-product-icons.pdf の頁
PAGES = {"ai-machine-learning": 8, "compute": 11, "containers": 12, "data-analytics": 13, "databases": 14,
         "developer-tools": 15, "devops": 16, "integration-services": 18, "networking": 25, "observability": 26,
         "operations": 27, "security-identity": 28, "serverless-computing": 29, "storage": 30}


def product_of(name: str) -> str | None:
    """名前の先頭にあるプロダクト名（長いほうを優先）。"""
    flat = " ".join(name.replace("／", " ").split())
    hits = [p for p in PRODUCTS if flat == p or flat.startswith(p + " ")]
    return max(hits, key=len) if hits else None

HEAD_KEYS = ("幅", "列幅", "列間", "行高", "行間", "凡例", "凡例の位置", "表示の幅")
MARK_RE = re.compile(r"\s*\[([^\[\]]+)\]\s*$")
POS_RE = re.compile(r"(\d+)(?:-(\d+))?,(\d+)(?:-(\d+))?")
NAME_RE = re.compile(r"[A-Za-z_][\w-]*")


def _marks(rest: str) -> tuple[str, list[str]]:
    """行末の `[…]` を外して返す（書いた順）。"""
    marks: list[str] = []
    while m := MARK_RE.search(rest):
        marks.insert(0, m.group(1).strip())
        rest = rest[:m.start()]
    return rest.strip(), marks


def _span(a: str, b: str | None, ln: int, what: str) -> tuple[int, int]:
    lo, hi = int(a), int(b) if b is not None else int(a)
    if hi < lo:
        raise ArchError(f"{ln}行目: {what}の範囲が逆: {a}-{b}")
    return lo, hi


def _pos(s: str, ln: int) -> tuple[tuple[int, int], tuple[int, int]]:
    m = POS_RE.fullmatch(s)
    if not m:
        raise ArchError(f"{ln}行目: 位置は `列,行`（0から。`1-2` で2つにまたがる）: {s!r}")
    return _span(m.group(1), m.group(2), ln, "列"), _span(m.group(3), m.group(4), ln, "行")


def _floats(v: str, ln: int, key: str) -> list[float]:
    try:
        xs = [float(x) for x in v.split()]
    except ValueError as e:
        raise ArchError(f"{ln}行目: `{key}` は数で書く: {v!r}") from e
    if not xs or any(x <= 0 for x in xs) and key not in ("列間", "行間"):
        raise ArchError(f"{ln}行目: `{key}` は正の数で書く: {v!r}")
    if any(x < 0 for x in xs):
        raise ArchError(f"{ln}行目: `{key}` は0以上で書く: {v!r}")
    return xs


def _item(kind: str, ln: int, tokens: list[str], rest: str) -> Item:
    if len(tokens) < 3 or not NAME_RE.fullmatch(tokens[1]):
        raise ArchError(f"{ln}行目: `{kind} 名 列,行 …` の名は英数字で書く: {' '.join(tokens[:2])!r}")
    cols, rows = _pos(tokens[2], ln)
    text, marks = _marks(rest)
    it = Item(tokens[1], cols, rows, "", ln)
    badges = []
    for mk in marks:
        if mk == "灰":
            it.gray = True
        elif mk == "点線":
            it.dashed = True
        elif mk == "青":
            if kind != "枠":
                raise ArchError(f"{ln}行目: `[青]` は枠だけに付ける")
            it.blue = True
        else:
            badges.append(mk)
    if len(badges) > 1:
        raise ArchError(f"{ln}行目: ラベルは1つだけ: {badges}")
    if badges:
        it.badge, it.dashed = badges[0], True
    if kind == "箱":
        it.icon = None if tokens[3] == "-" else tokens[3]
        names = [s.strip() for s in text.split("｜")]
        it.title, it.subs = names[0], [s for s in names[1:] if s]
    else:
        it.title = text
    if not it.title:
        what = "（アイコンには何のプロダクトかを添える）" if kind == "箱" else ""
        raise ArchError(f"{ln}行目: {kind} {it.id} に名前が無い{what}")
    return it


def parse(text: str) -> Diagram:
    """テキストを読んで Diagram にする。誤りは何行目かを言う ArchError。"""
    head: dict[str, list[tuple[int, str]]] = {}
    zones: list[Item] = []
    boxes: list[Item] = []
    edges: list[Edge] = []
    for ln, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        key = line.split(maxsplit=1)[0]
        if key in HEAD_KEYS:
            v = line[len(key):].strip()
            if not v:
                raise ArchError(f"{ln}行目: `{key}` の値が無い")
            head.setdefault(key, []).append((ln, v))
        elif key in ("箱", "枠"):
            n = 4 if key == "箱" else 3
            tokens = line.split(maxsplit=n)
            if len(tokens) < n + 1:
                form = "箱 名 列,行 アイコン 名前｜説明 [ラベル]" if key == "箱" else "枠 名 列,行 見出し [ラベル]"
                raise ArchError(f"{ln}行目: `{form}` の形で書く: {line!r}")
            (boxes if key == "箱" else zones).append(_item(key, ln, tokens[:n], tokens[n]))
        elif key == "矢印":
            tokens = line.split(maxsplit=4)
            if len(tokens) < 4 or tokens[2] not in (">", "<", "<>"):
                raise ArchError(f"{ln}行目: `矢印 名 > 名 文字 [指定]`（向きは > < <>）の形で書く: {line!r}")
            label, marks = _marks(tokens[4] if len(tokens) > 4 else "")
            bad = [m for m in marks if m not in ("灰", "点線")]
            if bad:
                raise ArchError(f"{ln}行目: 矢印の印は [灰]・[点線] だけ（理由は矢印の文字に書く）: {bad}")
            a, op, b = tokens[1], tokens[2], tokens[3]
            if op == "<":
                a, b = b, a
            edges.append(Edge(a, b, op == "<>", label, "灰" in marks, "点線" in marks, ln))
        else:
            raise ArchError(f"{ln}行目: 知らない行の頭 {key!r}（{'・'.join(HEAD_KEYS + ('箱', '枠', '矢印'))}）")
    if not boxes:
        raise ArchError("箱が1つも無い")

    n_cols = max(it.cols[1] for it in boxes + zones) + 1
    n_rows = max(it.rows[1] for it in boxes + zones) + 1
    legend_at = None
    if "凡例の位置" in head:
        ln, v = head["凡例の位置"][-1]
        (c0, c1), (r0, r1) = _pos(v, ln)
        if c0 != c1 or r0 != r1:
            raise ArchError(f"{ln}行目: 凡例の位置は1つのマス: {v!r}")
        legend_at = (c0, r0)
        n_cols, n_rows = max(n_cols, c0 + 1), max(n_rows, r0 + 1)

    def per(key: str, n: int, default: float) -> list[float]:
        if key not in head:
            return [default] * n
        ln, v = head[key][-1]
        xs = _floats(v, ln, key)
        if len(xs) == 1:
            return xs * n
        if len(xs) != n:
            raise ArchError(f"{ln}行目: `{key}` は1つか{n}個: {v!r}")
        return xs

    def one(key: str) -> float | None:
        if key not in head:
            return None
        ln, v = head[key][-1]
        xs = _floats(v, ln, key)
        if len(xs) != 1:
            raise ArchError(f"{ln}行目: `{key}` は1つの数: {v!r}")
        return xs[0]

    d = Diagram(one("幅") or WIDTH_IN, per("列幅", n_cols, 1.0), per("列間", n_cols - 1, COL_GAP),
                per("行高", n_rows, ROW_H), per("行間", n_rows - 1, ROW_GAP), [v for _, v in head.get("凡例", [])],
                zones, boxes, edges, legend_at, one("表示の幅"))
    _validate(d)
    return d


def _cells(it: Item) -> set[tuple[int, int]]:
    return {(c, r) for c in range(it.cols[0], it.cols[1] + 1) for r in range(it.rows[0], it.rows[1] + 1)}


def _validate(d: Diagram) -> None:
    seen: dict[str, int] = {}
    for it in d.zones + d.boxes:
        if it.id in seen:
            raise ArchError(f"{it.line}行目: 名前 {it.id} が {seen[it.id]}行目と重なる")
        seen[it.id] = it.line
    for b in d.boxes:
        if b.icon is None:
            continue
        if b.icon not in CATALOG:
            raise ArchError(f"{b.line}行目: 知らないアイコンのキー {b.icon!r}。`python3 archfig.py list` で確認する")
        p = product_of(b.title)
        if p is None:
            raise ArchError(f"{b.line}行目: 箱 {b.id} の名前の先頭に、アイコン {b.icon} が何のプロダクトかを書く"
                            "（例 `Cloud Run｜API`。アイコンだけでは何か分からない）")
        if PRODUCTS[p] != b.icon:
            page = f"（google-cloud-product-icons.pdf の p{PAGES[PRODUCTS[p]]} の対応表）" if PRODUCTS[p] in PAGES else ""
            raise ArchError(f"{b.line}行目: {p} のアイコンは {PRODUCTS[p]}{page}。{b.icon} ではない")
    for i, a in enumerate(d.boxes):
        for b in d.boxes[i + 1:]:
            if _cells(a) & _cells(b):
                raise ArchError(f"{b.line}行目: 箱 {b.id} が箱 {a.id} と重なる")
    for i, a in enumerate(d.zones):
        for b in d.zones[i + 1:]:
            if _cells(a) & _cells(b):
                raise ArchError(f"{b.line}行目: 枠 {b.id} が枠 {a.id} と重なる（入れ子は描かない）")
    for z in d.zones:
        for b in d.boxes:
            inside = _cells(b) & _cells(z)
            if inside and inside != _cells(b):
                raise ArchError(f"{b.line}行目: 箱 {b.id} が枠 {z.id} の内と外にまたがる")
            if inside and z.gray:
                b.gray = True    # 灰の枠（今の仕組み）の中の箱は灰
    names = {b.id for b in d.boxes}
    for e in d.edges:
        for n in (e.a, e.b):
            if n not in names:
                raise ArchError(f"{e.line}行目: 矢印の先 {n} が箱の名前でない（枠には矢印を引かない）")
        if e.a == e.b:
            raise ArchError(f"{e.line}行目: 矢印の両端が同じ箱 {e.a}")
    if d.legend_at is not None:
        for b in d.boxes:
            if d.legend_at in _cells(b):
                raise ArchError(f"凡例の位置 {d.legend_at[0]},{d.legend_at[1]} に箱 {b.id} がある。空いたマスにする")
    marked = [it.line for it in d.zones + d.boxes if it.gray or it.dashed or it.badge] + \
             [e.line for e in d.edges if e.gray or e.dashed]
    if marked and not d.legend:
        raise ArchError(f"{min(marked)}行目: 灰・点線・ラベルを使うなら `凡例` で意味を書く（例 `凡例 橙の点線＝まだ無いもの`）")


# ---- 配置と矢印の道 ----

def layout(d: Diagram) -> Layout:
    """列・行の番号から、箱・枠・凡例のインチの矩形（y は上へ）を決める。"""
    n_cols, n_rows = len(d.col_w), len(d.row_h)
    starts_c = {z.cols[0] for z in d.zones}; ends_c = {z.cols[1] for z in d.zones}
    starts_r = {z.rows[0] for z in d.zones}; ends_r = {z.rows[1] for z in d.zones}
    lead = ZPAD if 0 in starts_c else 0.0
    trail = ZPAD if n_cols - 1 in ends_c else 0.0
    gaps = [g + (ZPAD if c + 1 in starts_c else 0) + (ZPAD if c in ends_c else 0) for c, g in enumerate(d.col_gap)]
    avail = d.width - 2 * MARGIN - lead - trail - sum(gaps)
    if avail <= 0:
        raise ArchError(f"列間の合計が図の幅を超える（{sum(gaps):.2f} インチ）")
    unit = avail / sum(d.col_w)
    xs, x = [], MARGIN + lead
    for c in range(n_cols):
        xs.append((x, x + d.col_w[c] * unit))
        x += d.col_w[c] * unit + (gaps[c] if c < n_cols - 1 else 0)
    tops, depth = [], MARGIN
    for r in range(n_rows):
        if r:
            depth += d.row_gap[r - 1] + (ZPAD if r - 1 in ends_r else 0)
        if r in starts_r:
            depth += ZHEAD + ZPAD
        tops.append((depth, depth + d.row_h[r]))
        depth += d.row_h[r]
    depth += ZPAD if n_rows - 1 in ends_r else 0
    legend_y = depth + 0.05
    if d.legend_at is None and d.legend:
        depth = legend_y + len(d.legend) * SIZE * LINE_H / 72
    height = depth + MARGIN
    # 凡例の範囲: 既定は図の下。凡例の位置があれば、そのマスと、その上の枠の見出しの部分
    # 箱: (xs[c0][0], height - tops[r1][1], xs[c1][1], height - tops[r0][0])
    # 枠: 箱の矩形を ZPAD だけ広げ、上に ZHEAD を足す
    to_y = lambda top: height - top          # noqa: E731  上からの深さ → 下からの高さ
    rects: dict[str, tuple[float, float, float, float]] = {}
    for b in d.boxes:
        (c0, c1), (r0, r1) = b.cols, b.rows
        rects[b.id] = (xs[c0][0], to_y(tops[r1][1]), xs[c1][1], to_y(tops[r0][0]))
    for z in d.zones:
        (c0, c1), (r0, r1) = z.cols, z.rows
        rects[z.id] = (xs[c0][0] - ZPAD, to_y(tops[r1][1]) - ZPAD, xs[c1][1] + ZPAD, to_y(tops[r0][0]) + ZPAD + ZHEAD)
    if d.legend_at is not None:
        c, r = d.legend_at
        head = ZHEAD + ZPAD if r in starts_r else 0.0
        legend = (xs[c][0], to_y(tops[r][1]), xs[c][1], to_y(tops[r][0] - head))
    else:
        legend = (MARGIN, MARGIN, d.width - MARGIN, to_y(legend_y))
    return Layout(d.width, height, rects, legend)


def route(a, b, others):
    """箱 a の縁から箱 b の縁への経路（点の列）。まっすぐか L 字で、ほかの箱（others）を横切らないもの。無ければ None。"""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    lo, hi = max(ay0, by0), min(ay1, by1)
    if hi - lo > 0.05:                                   # 行が重なる → 横にまっすぐ
        y = (lo + hi) / 2
        cands = [[(ax1, y), (bx0, y)] if ax1 <= bx0 else [(ax0, y), (bx1, y)]]
    else:
        lo, hi = max(ax0, bx0), min(ax1, bx1)
        if hi - lo > 0.05:                               # 列が重なる → 縦にまっすぐ
            x = (lo + hi) / 2
            cands = [[(x, ay0), (x, by1)] if by1 <= ay0 else [(x, ay1), (x, by0)]]
        else:                                            # L 字を2通り
            acx, acy, bcx, bcy = (ax0 + ax1) / 2, (ay0 + ay1) / 2, (bx0 + bx1) / 2, (by0 + by1) / 2
            h_first = [(ax1 if bcx > acx else ax0, acy), (bcx, acy), (bcx, by1 if acy > bcy else by0)]
            v_first = [(acx, ay0 if bcy < acy else ay1), (acx, bcy), (bx0 if acx < bcx else bx1, bcy)]
            cands = [h_first, v_first]
    for pts in cands:
        if not any(_crosses(pts, r) for r in others):    # 線分の外接矩形とほかの箱（端は eps=1e-6 だけ内側）
            return pts
    return None


# ---- 描画 ----

def _crosses(pts, rect, eps=1e-6) -> bool:
    x0, y0, x1, y1 = rect
    for (ax_, ay), (bx, by) in zip(pts, pts[1:]):
        lo_x, hi_x, lo_y, hi_y = min(ax_, bx), max(ax_, bx), min(ay, by), max(ay, by)
        if hi_x > x0 + eps and lo_x < x1 - eps and hi_y > y0 + eps and lo_y < y1 - eps:
            return True
    return False




def _inches(ax, artist, renderer, pad_pt: float = 0.0) -> Bbox:
    bb = artist.get_window_extent(renderer).transformed(ax.transData.inverted())
    p = pad_pt / 72
    return Bbox.from_extents(bb.x0 - p, bb.y0 - p, bb.x1 + p, bb.y1 + p)


def _overlap(p: Bbox, q: Bbox, eps: float = 0.03) -> bool:
    """範囲が重なるか。文字の範囲は字面より上下に広いので、0.03インチ（スライド上約3px）までは重ねてよい。"""
    return p.x1 - eps > q.x0 and q.x1 - eps > p.x0 and p.y1 - eps > q.y0 and q.y1 - eps > p.y0


def draw(text: str, icons: str | Path = "icons"):
    """テキストを読んで構成図を描く。返り値は ax。図の大きさは列と行から決まる（セルの fig-width は効かない）。"""
    d = parse(text)
    icons = Path(icons)
    for b in d.boxes:
        if b.icon and not (icons / f"{b.icon}.png").is_file():
            raise ArchError(f"{b.line}行目: アイコン {icons / (b.icon + '.png')} が無い。"
                            f"`python3 archfig.py copy --from <fetch したフォルダ> --to {icons} {b.icon}` で置く")
    lay = layout(d)
    k = d.shown / lay.width if d.shown else 1.0      # 座標は組んだ幅のインチのまま、図と文字と線を k 倍にする
    figs.setup(SIZE)
    fig = plt.figure(figsize=(lay.width * k, lay.height * k))
    try:
        ax = _render(fig, d, lay, icons, k)
    except ArchError:
        plt.close(fig)
        raise
    return ax


def _render(fig, d: Diagram, lay: Layout, icons: Path, k: float = 1.0):
    fs = SIZE * k                                     # 描く文字の大きさ。寸法の計算（lh など）は組んだ大きさの SIZE のまま
    ax = fig.add_axes((0, 0, 1, 1))
    ax.set_xlim(0, lay.width)
    ax.set_ylim(0, lay.height)
    ax.set_autoscale_on(False)
    ax.axis("off")
    renderer = fig.canvas.get_renderer()
    texts: list[tuple[str, str, Bbox]] = []          # (どの箱・枠・矢印の文字か, 説明, 範囲)
    lh = SIZE * LINE_H / 72

    def badge(x, y, s, ha, owner):
        t = ax.text(x, y, s, ha=ha, va="center", fontsize=fs, color=ORANGE, weight="bold", zorder=6,
                    bbox=dict(boxstyle="round,pad=0.25", fc="white", ec=ORANGE, lw=1.2 * k))
        bb = _inches(ax, t, renderer, SIZE * 0.25)
        texts.append((owner, f"ラベル「{s}」", bb))
        return bb

    for z in d.zones:
        x0, y0, x1, y1 = lay.rects[z.id]
        ec = ORANGE if z.dashed else ("none" if z.blue else (LINE if z.gray else BLUE))
        fc = ZONE_BLUE if z.blue else (BG if z.gray else "white")
        ax.add_patch(FancyBboxPatch((x0, y0), x1 - x0, y1 - y0, boxstyle="round,pad=0,rounding_size=0.08",
                                    fc=fc, ec=ec, lw=1.4 * k, ls=DASH if z.dashed else "-", zorder=0))
        t = ax.text(x0 + 0.14, y1 - ZHEAD / 2 - 0.03, z.title, ha="left", va="center", fontsize=fs,
                    weight="bold", color=MUTED if z.gray else INK, zorder=5)
        bb = _inches(ax, t, renderer)
        texts.append((z.id, f"見出し「{z.title}」", bb))
        right = bb.x1
        if z.badge:                                   # ラベルは枠の右上（見出しの続きに置くと、下の箱のラベルと重なりやすい）
            zb = badge(x1 - 0.14, y1 - ZHEAD / 2 - 0.03, z.badge, "right", z.id)
            right = bb.x1 + 0.2 + zb.width
        if right > x1 - 0.1:
            raise ArchError(f"{z.line}行目: 枠 {z.id} の見出しが枠の幅に収まらない（{right - x0:.2f} > {x1 - x0 - 0.1:.2f}"
                            " インチ）。見出しかラベルを短くする")

    boxes = {b.id: lay.rects[b.id] for b in d.boxes}
    for e in d.edges:
        others = [r for k, r in boxes.items() if k not in (e.a, e.b)]
        pts = route(boxes[e.a], boxes[e.b], others)
        if pts is None:
            raise ArchError(f"{e.line}行目: 矢印 {e.a} > {e.b} がほかの箱を横切る。箱を同じ行か列に並べる")
        color = ORANGE if e.dashed else (MUTED if e.gray else ARROW)
        ax.add_patch(FancyArrowPatch(path=MPath(pts), arrowstyle="<|-|>" if e.both else "-|>", mutation_scale=16 * k,
                                     lw=1.6 * k, color=color, ls=DASH if e.dashed else "-", shrinkA=0, shrinkB=0,
                                     zorder=2))
        if e.label:
            # 置く位置は最も長い区間の上。中ほどから順に、箱にもほかの文字にも重ならない所を探す
            seg = max(zip(pts, pts[1:]), key=lambda s: abs(s[0][0] - s[1][0]) + abs(s[0][1] - s[1][1]))
            t = ax.text(0, 0, e.label.replace("／", "\n"), ha="center", va="center", fontsize=fs,
                        color=ORANGE if e.dashed else INK, linespacing=LINE_H, zorder=5,
                        bbox=dict(boxstyle="square,pad=0.15", fc="white", ec="none"))
            for f in sorted((k / 40 for k in range(4, 37)), key=lambda f: abs(f - 0.5)):
                t.set_position((seg[0][0] + (seg[1][0] - seg[0][0]) * f, seg[0][1] + (seg[1][1] - seg[0][1]) * f))
                bb = _inches(ax, t, renderer, SIZE * 0.15)
                if not any(_overlap(bb, Bbox.from_extents(*r)) for r in boxes.values()) \
                        and not any(_overlap(bb, q) for _, _, q in texts):
                    break
            else:
                raise ArchError(f"{e.line}行目: 矢印 {e.a} > {e.b} の文字「{e.label}」を置く位置が無い（箱か文字に重なる）。"
                                "列間（行間）を広げるか、文字を短くする（`／` で改行できる）")
            texts.append((f"{e.a}>{e.b}", f"矢印の文字「{e.label}」", bb))

    for b in d.boxes:
        x0, y0, x1, y1 = lay.rects[b.id]
        ax.add_patch(FancyBboxPatch((x0, y0), x1 - x0, y1 - y0, boxstyle="round,pad=0,rounding_size=0.06",
                                    fc=BG if b.gray else "white", ec=ORANGE if b.dashed else LINE,
                                    lw=(1.4 if b.dashed else 1.2) * k, ls=DASH if b.dashed else "-", zorder=3))
        name = b.title.split("／")
        icon = ICON_IN if b.icon else 0.0
        head_h = max(icon, (len(name) - 1) * lh + SIZE / 72)
        block = head_h + (0.04 + (len(b.subs) - 1) * lh + SIZE / 72 if b.subs else 0)
        if block > (y1 - y0) - 2 * VPAD + 1e-6:
            raise ArchError(f"{b.line}行目: 箱 {b.id} の文字が高さに収まらない（要 {block + 2 * VPAD:.2f}、"
                            f"ある {y1 - y0:.2f} インチ）。行高を上げるか、説明を減らす")
        top = (y0 + y1) / 2 + block / 2
        if b.badge:                                   # ラベルの下へ、余白のぶんだけ文字を下げる
            top = max(y0 + VPAD + block, min(top, y1 - 0.25))
        cy = top - head_h / 2
        if b.icon:
            img = plt.imread(icons / f"{b.icon}.png")
            ax.imshow(img, extent=(x0 + PAD, x0 + PAD + ICON_IN, cy - ICON_IN / 2, cy + ICON_IN / 2),
                      interpolation="antialiased", aspect="auto", zorder=4)
        tx = x0 + PAD + (icon + ICON_GAP if b.icon else 0)
        t = ax.text(tx, cy, "\n".join(name), ha="left", va="center", fontsize=fs, weight="bold",
                    color=MUTED if b.gray else INK, linespacing=LINE_H, zorder=5)
        parts = [(t, tx, b.title)]
        if b.subs:
            s = ax.text(x0 + PAD, top - head_h - 0.04, "\n".join(b.subs), ha="left", va="top", fontsize=fs,
                        color=MUTED, linespacing=LINE_H, zorder=5)
            parts.append((s, x0 + PAD, "｜".join(b.subs)))
        for art, left, label in parts:
            bb = _inches(ax, art, renderer)
            if bb.x1 > x1 - PAD + 1e-6:
                raise ArchError(f"{b.line}行目: 箱 {b.id} の「{label}」が幅に収まらない（{bb.x1 - left:.2f} > "
                                f"{x1 - PAD - left:.2f} インチ）。列幅を広げるか、`／` で折る・説明を短くする")
            texts.append((b.id, f"「{label}」", bb))
        if b.badge:
            bb = badge(x1 - 0.1, y1 - 0.09, b.badge, "right", b.id)     # 上の縁にかける（枠の見出しに届かない高さ）
            if bb.x0 < x0 + 0.05:
                raise ArchError(f"{b.line}行目: 箱 {b.id} のラベル「{b.badge}」が箱の幅に収まらない。ラベルを短くする")

    lx0, ly0, lx1, ly1 = lay.legend
    for i, s in enumerate(d.legend):
        t = ax.text(lx0, ly1 - i * lh, s, ha="left", va="top", fontsize=fs, color=MUTED, zorder=5)
        bb = _inches(ax, t, renderer)
        if bb.x1 > lx1 + 1e-6 or bb.y0 < ly0 - 0.03:
            raise ArchError(f"凡例「{s}」が{'図の幅' if d.legend_at is None else '凡例の位置のマス'}に収まらない。"
                            "`凡例` の行を分けるか短くする")
        texts.append(("凡例", f"凡例「{s}」", bb))

    for i, (oa, la, pa) in enumerate(texts):
        for ob, lb, pb in texts[i + 1:]:
            if not (oa == ob and not ("ラベル" in la or "ラベル" in lb)) and _overlap(pa, pb):
                raise ArchError(f"{la}（{oa}）と{lb}（{ob}）が重なる。位置か文字を変える")
    return ax


# ---- アイコンの入手（取ってきたものは専用の空のフォルダに置く。中のスクリプトは実行しない） ----

# zip の上にフォルダが1階層あっても読む（"<上のフォルダ>/Unique Icons/Cloud Run/PNG/….png"）
MEMBER_RE = re.compile(r"(?:[^/]+/)*(?:Unique Icons|Category Icons)/([^/]+)/(PNG|SVG)/[^/]+\.(?:png|svg)", re.I)


def extract(zip_path: Path, out: Path) -> dict[str, list[str]]:
    """zip から PNG・SVG だけを out/png/<キー>.png・out/svg/<キー>.svg に書く。zip の中の名前はパスに使わない。"""
    found: dict[str, list[str]] = {}
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            m = MEMBER_RE.fullmatch(info.filename)
            if not m or info.is_dir():
                continue
            key, kind = slug(m.group(1)), m.group(2).lower()
            if key not in CATALOG:
                found.setdefault("(カタログに無い)", []).append(info.filename)
                continue
            dst = out / kind / f"{key}.{kind}"
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(zf.read(info))
            found.setdefault(key, []).append(info.filename)
    return found


def sha256(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def fetch(out: Path) -> None:
    out = out.expanduser()
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} が空でない。取ってきたものは専用の空のフォルダに置く")
    raw = out / "downloads"
    raw.mkdir(parents=True)
    lines = [f"取得日 {date.today().isoformat()}", f"公式のページ {PAGE}", ""]
    for name, url in URLS.items():
        req = urllib.request.Request(url, headers={"User-Agent": "archfig"})
        with urllib.request.urlopen(req, timeout=120) as r:
            (raw / name).write_bytes(r.read())
        lines.append(f"{name}  {url}  sha256={sha256(raw / name)}  {(raw / name).stat().st_size} bytes")
    found = extract(raw / "core-products-icons.zip", out) | extract(raw / "category-icons.zip", out)
    missing = sorted(set(CATALOG) - set(found))
    extra = found.get("(カタログに無い)", [])
    lines += ["", NOTICE]
    (out / "SOURCE.txt").write_text("\n".join(lines), encoding="utf-8")
    print(f"{out}: アイコン {len(set(found) - {'(カタログに無い)'})} 種（png/・svg/）。出所は SOURCE.txt")
    if missing or extra:
        print(f"カタログと zip が食い違う。CATALOG を直す: 無いキー {missing}、カタログに無いもの {extra[:5]}",
              file=sys.stderr)


def copy(src: Path, dst: Path, keys: list[str]) -> None:
    src, dst = src.expanduser(), dst.expanduser()
    bad = [k for k in keys if k not in CATALOG]
    if bad:
        raise SystemExit(f"知らないキー {bad}。`python3 archfig.py list` で確認する")
    dst.mkdir(parents=True, exist_ok=True)
    for k in keys:
        f = src / "png" / f"{k}.png"
        if not f.is_file():
            raise SystemExit(f"{f} が無い。先に `archfig.py fetch --out {src}`")
        shutil.copyfile(f, dst / f.name)                        # バイトのままコピーする（形と色を変えない）
    head = (src / "SOURCE.txt").read_text(encoding="utf-8").split("\n\n" + NOTICE.splitlines()[0])[0] \
        if (src / "SOURCE.txt").is_file() else "出所の記録が無い（fetch で取ったものを使う）"
    def origin(key):
        kind, d = CATALOG[key]
        if kind == "unique":
            return f"core-products-icons.zip の Unique Icons/{d}"
        used = "・".join(n for n, k in PRODUCTS.items() if k == key)
        page = f"PDF p{PAGES[key]}" if key in PAGES else "PDF"
        return f"category-icons.zip の Category Icons/{d}（{page} の対応表で {used or 'この分類'} に使う）"

    rows = [f"{p.name}  sha256={sha256(p)}  ← {origin(p.stem)}" for p in sorted(dst.glob("*.png")) if p.stem in CATALOG]
    (dst / "SOURCE.txt").write_text(f"{head}\n\nこのフォルダのアイコン（変えずにコピーした）\n" + "\n".join(rows)
                                    + "\n\n" + NOTICE, encoding="utf-8")
    print(f"{dst}: {len(keys)} 個をコピーした。出所は {dst / 'SOURCE.txt'}")


def list_keys() -> None:
    print("アイコンのキー（unique＝プロダクト固有、category＝分類）")
    for key, (kind, d) in sorted(CATALOG.items()):
        print(f"  {key:28} {kind:9} {d}")
    print("\nプロダクト名 → キー（箱の名前の先頭に書いたプロダクト名で、アイコンが合うかを確認する）")
    for name, key in sorted(PRODUCTS.items()):
        print(f"  {name:32} {key}")


def main() -> int:
    ap = argparse.ArgumentParser(description="構成図のアイコンの入手と確認（描くのは qmd のセルの archfig.draw）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="公式の zip と対応表の PDF を空のフォルダに取り、PNG・SVG を取り出す")
    f.add_argument("--out", type=Path, required=True)
    c = sub.add_parser("copy", help="使うアイコンだけをデッキの icons/ に変えずにコピーし、出所を SOURCE.txt に書く")
    c.add_argument("--from", dest="src", type=Path, required=True)
    c.add_argument("--to", dest="dst", type=Path, required=True)
    c.add_argument("keys", nargs="+")
    sub.add_parser("list", help="キーと、プロダクト名からキーへの対応を出す")
    a = ap.parse_args()
    if a.cmd == "fetch":
        fetch(a.out)
    elif a.cmd == "copy":
        copy(a.src, a.dst, a.keys)
    else:
        list_keys()
    return 0


if __name__ == "__main__":
    sys.exit(main())
