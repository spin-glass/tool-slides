"""archfig.py（qmd に書いたテキストから構成図を描く）を確認する。

    .venv/bin/python -m unittest discover -s tests

アイコンはテストの中で単色の小さな PNG を作る（公式のアイコンをリポジトリに置かない）。
"""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / ".claude/skills/slides/scripts"))
import archfig  # noqa: E402
import lint_slides as lint  # noqa: E402

EXAMPLE = """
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
"""


def make_icons(folder: Path, keys=("cloud-run", "cloud-sql", "developer-tools", "bigquery")) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    for k in keys:
        img = np.zeros((16, 16, 4))
        img[..., 2] = img[..., 3] = 1.0
        plt.imsave(folder / f"{k}.png", img)
    return folder


class Parse(unittest.TestCase):
    def test_positions_badges_and_edges(self):
        d = archfig.parse(EXAMPLE)
        bq = next(b for b in d.boxes if b.id == "bq")
        self.assertEqual((bq.cols, bq.rows, bq.badge, bq.dashed), ((3, 3), (0, 1), "未作成", True))
        sch = next(b for b in d.boxes if b.id == "sch")
        self.assertEqual((sch.title, sch.subs, sch.icon), ("Cloud／Scheduler", ["夜に起動"], "developer-tools"))
        self.assertEqual(next(b for b in d.boxes if b.id == "usr").icon, None)
        self.assertEqual(d.col_gap, [0.6, 0.45, 1.1])
        e = d.edges[-1]
        self.assertEqual((e.a, e.b, e.label, e.both), ("job", "bq", "書き込み", False))

    def test_left_arrow_is_stored_as_right_and_both(self):
        d = archfig.parse("箱 a 0,0 - A\n箱 b 1,0 - B\n矢印 a < b 戻す\n矢印 a <> b")
        self.assertEqual([(e.a, e.b, e.both) for e in d.edges], [("b", "a", False), ("a", "b", True)])

    def test_gray_zone_grays_its_boxes_and_blue_is_not_a_badge(self):
        d = archfig.parse("凡例 灰＝今の仕組み\n枠 old 0-1,0 今の仕組み [灰]\n箱 a 0,0 - A\n箱 b 1,0 - B\n箱 c 2,0 - C")
        self.assertEqual([b.gray for b in d.boxes], [True, True, False])
        d = archfig.parse("枠 p 0,0 プロジェクト [青]\n箱 a 0,0 - A")
        self.assertEqual((d.zones[0].blue, d.zones[0].badge, d.zones[0].dashed), (True, None, False))

    def test_legend_cell(self):
        d = archfig.parse("凡例の位置 1,1\n凡例 a\n箱 a 0,0 - A")
        self.assertEqual(d.legend_at, (1, 1))
        self.assertEqual((len(d.col_w), len(d.row_h)), (2, 2))

    def test_errors_name_the_line(self):
        cases = [
            ("箱 a 0,0 - A\n丸 b", "2行目.*知らない行の頭"),
            ("箱 a 0;0 - A", "1行目.*位置"),
            ("箱 a 0,0 - A\n箱 a 1,0 - B", "2行目.*重なる"),
            ("凡例 x", "箱が1つも無い"),
            ("箱 a 0,0 no-such-icon A", "知らないアイコン"),
            ("箱 a 0,0 cloud-storage Cloud／Scheduler", "developer-tools.*p15"),
            ("箱 a 0,0 cloud-run 集計の処理", "プロダクト"),
            ("箱 a 0,0 -", "形で書く"),
            ("箱 a 0-1,0 - A\n箱 b 1,0 - B", "2行目.*箱 b が箱 a と重なる"),
            ("枠 x 0-1,0 X\n枠 y 1,0 Y\n箱 a 0,0 - A", "入れ子"),
            ("枠 x 0,0 X\n箱 a 0-1,0 - A", "内と外"),
            ("枠 x 0,0 X\n箱 a 0,0 - A\n箱 b 1,0 - B\n矢印 a > x", "箱の名前でない"),
            ("箱 a 0,0 - A [未作成]", "凡例"),
            ("箱 a 0,0 - A\n箱 b 1,0 - B\n矢印 a > b [未作成]", "矢印の印"),
            ("凡例の位置 0,0\n凡例 x\n箱 a 0,0 - A", "空いたマス"),
            ("列間 1 2\n箱 a 0,0 - A\n箱 b 1,0 - B", "1つか1個"),
        ]
        for text, pattern in cases:
            with self.subTest(text=text), self.assertRaisesRegex(archfig.ArchError, pattern):
                archfig.parse(text)


class Route(unittest.TestCase):
    def test_straight_when_rows_or_cols_overlap(self):
        self.assertEqual(archfig.route((0, 0, 1, 1), (2, 0, 3, 1), []), [(1, 0.5), (2, 0.5)])
        self.assertEqual(archfig.route((0, 2, 1, 3), (0, 0, 1, 1), []), [(0.5, 2), (0.5, 1)])

    def test_l_shape_avoids_a_box(self):
        a, b = (0, 2, 1, 3), (2, 0, 3, 1)
        h_first = archfig.route(a, b, [])
        self.assertEqual(len(h_first), 3)
        blocker = (1.8, 2.2, 2.6, 2.8)     # 横→縦の曲がり角の上
        pts = archfig.route(a, b, [blocker])
        self.assertNotEqual(pts, h_first)
        self.assertFalse(archfig._crosses(pts, blocker))

    def test_no_route_through_a_box_between(self):
        self.assertIsNone(archfig.route((0, 0, 1, 1), (4, 0, 5, 1), [(2, 0, 3, 1)]))


class Draw(unittest.TestCase):
    def setUp(self):
        self.icons = make_icons(Path(tempfile.mkdtemp()) / "icons")

    def tearDown(self):
        plt.close("all")

    def test_example_draws_at_slide_width(self):
        ax = archfig.draw(EXAMPLE, icons=self.icons)
        w, h = ax.figure.get_size_inches()
        self.assertAlmostEqual(w, 13.3)
        self.assertAlmostEqual(h, 2.88, places=2)

    def test_shown_width_scales_text_and_lines(self):
        ax = archfig.draw("幅 20\n表示の幅 10\n箱 a 0,0 - A\n箱 b 1,0 - B\n矢印 a > b", icons=self.icons)
        self.assertAlmostEqual(ax.figure.get_size_inches()[0], 10)
        self.assertAlmostEqual(max(t.get_fontsize() for t in ax.texts), archfig.SIZE / 2)

    def test_blue_zone_is_filled_without_line(self):
        ax = archfig.draw("枠 p 0-1,0 プロジェクト [青]\n箱 a 0,0 - A\n箱 b 1,0 - B", icons=self.icons)
        zone = ax.patches[0]
        self.assertEqual(matplotlib.colors.to_hex(zone.get_facecolor()), archfig.ZONE_BLUE)
        self.assertEqual(zone.get_edgecolor()[3], 0)

    def test_legend_in_a_cell_makes_the_figure_lower(self):
        base = "凡例 灰＝今の仕組み\n箱 a 0,0 - A [灰]\n箱 b 1,0 - B\n箱 c 0,1 - C"
        below = archfig.draw(base, icons=self.icons).figure.get_size_inches()[1]
        in_cell = archfig.draw(base + "\n凡例の位置 1,1", icons=self.icons).figure.get_size_inches()[1]
        self.assertLess(in_cell, below)

    def test_stops_and_closes_the_figure(self):
        before = len(plt.get_fignums())
        with self.assertRaisesRegex(archfig.ArchError, "幅に収まらない"):
            archfig.draw("列幅 1 20\n箱 a 0,0 - とても長い名前の箱がここに入る\n箱 b 1,0 - B", icons=self.icons)
        self.assertEqual(len(plt.get_fignums()), before)

    def test_missing_icon_shows_the_copy_command(self):
        with self.assertRaisesRegex(archfig.ArchError, "archfig.py copy"):
            archfig.draw("箱 a 0,0 compute-engine Compute Engine", icons=self.icons)


class Icons(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_extract_takes_only_catalog_icons_by_key(self):
        z = self.tmp / "core.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("x/Unique Icons/Cloud Run/PNG/Cloud_Run-512-color.png", b"png")
            zf.writestr("x/Unique Icons/Cloud Run/SVG/Cloud_Run-512-color.svg", b"svg")
            zf.writestr("x/Unique Icons/Cloud Run/run.sh", b"echo no")
            zf.writestr("Category Icons/Developer Tools/PNG/dev.png", b"cat")     # 上のフォルダが無い形も読む
            zf.writestr("x/Unique Icons/Not A Product/PNG/a.png", b"png")
        found = archfig.extract(z, self.tmp / "out")
        self.assertEqual((self.tmp / "out/png/cloud-run.png").read_bytes(), b"png")
        self.assertEqual((self.tmp / "out/svg/cloud-run.svg").read_bytes(), b"svg")
        self.assertEqual((self.tmp / "out/png/developer-tools.png").read_bytes(), b"cat")
        self.assertFalse(list((self.tmp / "out").rglob("*.sh")))
        self.assertIn("(カタログに無い)", found)

    def test_copy_keeps_bytes_and_writes_source(self):
        src = self.tmp / "fetched"
        make_icons(src / "png", keys=("cloud-run", "developer-tools"))
        (src / "SOURCE.txt").write_text("取得日 2030-01-01\n\n" + archfig.NOTICE, encoding="utf-8")
        dst = self.tmp / "deck/icons"
        archfig.copy(src, dst, ["cloud-run", "developer-tools"])
        self.assertEqual((dst / "cloud-run.png").read_bytes(), (src / "png/cloud-run.png").read_bytes())
        text = (dst / "SOURCE.txt").read_text(encoding="utf-8")
        self.assertIn("取得日 2030-01-01", text)
        self.assertIn("Cloud Scheduler", text)
        self.assertIn("p15", text)

    def test_products_point_to_catalog_keys(self):
        self.assertEqual([k for k in archfig.PRODUCTS.values() if k not in archfig.CATALOG], [])
        self.assertEqual(archfig.product_of("Cloud／Scheduler"), "Cloud Scheduler")
        self.assertEqual(archfig.product_of("Cloud Run functions の処理"), "Cloud Run functions")


class Lint(unittest.TestCase):
    def found(self, cell: str):
        d = Path(tempfile.mkdtemp())
        (d / "index.qmd").write_text(
            "---\ntitle: t\n---\n\n<!-- audience: 試し -->\n<!-- action: 試す -->\n<!-- minutes: 3 -->\n"
            "<!-- budget: 1 -->\n<!-- status: approved -->\n\n## 構成 {kicker=\"設計\"}\n\n<!-- type: architecture -->\n\n"
            "```{python}\n" + cell + "\n```\n", encoding="utf-8")
        return [(i.severity, i.rule) for i in lint.check_deck(lint.parse_deck(d / "index.qmd"), {})]

    def test_architecture_type_and_fig_alt(self):
        found = self.found('_ = archfig.draw("箱 a 0,0 - A")')
        self.assertNotIn(("block", "type-unknown"), found)
        self.assertNotIn(("warning", "type-markup"), found)
        self.assertIn(("warning", "fig-alt"), found)      # archfig.draw のセルにも代替テキストを求める
        found = self.found('#| fig-alt: "構成"\n_ = archfig.draw("箱 a 0,0 - A")')
        self.assertNotIn(("warning", "fig-alt"), found)
        self.assertNotIn(("warning", "type-markup"), found)


if __name__ == "__main__":
    unittest.main()
