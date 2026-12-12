"""schedule.py（qmd に書いたテキストから線表を描く）の読み方を確認する。

    .venv/bin/python -m unittest discover -s tests
"""
import sys
import unittest
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / ".claude/skills/slides/scripts"))
import schedule  # noqa: E402

HEAD = "年 2037\n期間 10/26-12/28\n列名 12/28=1月\n線 12/26 12-25\n"


class Parse(unittest.TestCase):
    def rows(self, body):
        return schedule.parse(HEAD + body).rows

    def test_weeks_and_label(self):
        p = schedule.parse(HEAD + "Must 11/2-11/6 a")
        self.assertEqual(p.weeks, ["10/26", "11/2", "11/9", "11/16", "11/23", "11/30", "12/7", "12/14", "12/21", "1月"])

    def test_friday_fills_the_week(self):
        r = self.rows("Must 11/2-11/13 a")[0]
        self.assertEqual((r.start, r.length), (1, 2))

    def test_friday_stops_at_line(self):
        r = self.rows("Must 12/21-12/25 a")[0]
        self.assertAlmostEqual(r.start + r.length, 8 + 5 / 7)

    def test_single_date_is_its_week(self):
        r = self.rows("Must 12/30 a")[0]
        self.assertEqual((r.start, r.length), (9, 1))

    def test_open_end_fades(self):
        r = self.rows("Should 12/21- a")[0]
        self.assertTrue(r.fade)
        self.assertEqual((r.start, r.length), (8, 2))

    def test_section_and_comment(self):
        rows = self.rows("[区切り]  # 見出し\nMust 11/2-11/6 名前 に 空白\n# 注釈だけの行\n")
        self.assertEqual([(r.name, r.kind) for r in rows], [("区切り", None), ("名前 に 空白", "Must")])

    def test_errors_name_the_line(self):
        for body, word in [("Mast 11/2-11/6 a", "区分"), ("Must 11/6-11/2 a", "終わり"),
                           ("Must 13/1-13/2 a", "日付"), ("Must 10/19-10/23 a", "外"), ("Must 11/2 ", "3つ")]:
            with self.subTest(body=body), self.assertRaisesRegex(schedule.ScheduleError, word):
                self.rows(body)

    def test_period_must_be_mondays(self):
        with self.assertRaisesRegex(schedule.ScheduleError, "月曜"):
            schedule.parse("年 2037\n期間 10/27-12/28\nMust 11/2-11/6 a")


    def test_more_errors(self):
        """全角の空白、期間の前から始まる終わりの無い棒、期間の外の線、年の誤りは、何行目かを言う ScheduleError にする。"""
        rows = schedule.parse("年\u30002037\n期間\u300010/26-12/28\nMust\u300011/2-11/6\u3000a").rows
        self.assertEqual((rows[0].start, rows[0].name), (1, "a"))
        for text, word in [(HEAD + "Should 10/19- a", "外"), ("年 2037\n期間 10/26-12/28\n線 1/20 x\nMust 11/2-11/6 a", "線"),
                           ("年 20x7\n期間 10/26-12/28\nMust 11/2-11/6 a", "年"), ("年\n期間 10/26-12/28\nMust 11/2-11/6 a", "値"),
                           ("年 2037\n期間 10/26\nMust 11/2-11/6 a", "期間")]:
            with self.subTest(text=text), self.assertRaisesRegex(schedule.ScheduleError, word):
                schedule.parse(text)


class Draw(unittest.TestCase):
    def tearDown(self):
        plt.close("all")

    def test_draws_colored_labels(self):
        ax = schedule.draw(HEAD + "[区切り]\nMust 11/2-11/6 a\nShould 12/21- b")
        colors = [t.get_color() for t in ax.get_yticklabels()]
        self.assertEqual(colors[1:], [schedule.figs.BLUE, schedule.figs.ORANGE])

    def test_draws_on_the_given_ax(self):
        """ax を渡したときは、その図に描き、ほかの図（今の図）には触らない。"""
        fig, ax = plt.subplots()
        other = plt.figure()
        self.assertIs(schedule.draw(HEAD + "Must 11/2-11/6 a", ax=ax), ax)
        self.assertEqual(other.axes, [])


if __name__ == "__main__":
    unittest.main()
