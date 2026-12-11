"""lint_slides.py の検査が fixtures で期待どおりに出ることを確認する。

    python3 -m unittest discover -s tests -v
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / ".claude/skills/slides/scripts"))
import lint_slides as lint  # noqa: E402

NG = lint.load_ng_words(lint.NG_WORDS_FILE)   # 利用者ごとの辞書は足さない（手元の設定で結果を変えない）


def rules(name: str, severity: str) -> list[str]:
    deck = lint.parse_deck(ROOT / "tests/fixtures" / name)
    return [i.rule for i in lint.check_deck(deck, NG) if i.severity == severity]


class Fixtures(unittest.TestCase):
    def test_violations(self):
        blocks = rules("violations.qmd", "block")
        for rule in ("gate-missing", "title-label", "bullets", "placeholder", "title-taigen", "code-lines",
                     "budget", "body-chars", "title-length", "title-missing"):
            self.assertIn(rule, blocks)
        warnings = rules("violations.qmd", "warning")
        for rule in ("hedge", "hedge-density", "buzzword"):
            self.assertIn(rule, warnings)

    def test_bullets_counted_per_column(self):
        """列（.column）に分けた枚は列ごとに数える。左右で対比する型は合計すると必ず上限を超えるため。"""
        deck = lint.parse_deck(ROOT / "tests/fixtures/bullets_columns.qmd")
        hits = {i.slide.index: i for i in lint.check_deck(deck, NG) if i.rule == "bullets"}
        self.assertNotIn(1, hits)                       # 左3つ・右3つ（合計6つ）は出さない
        self.assertIn(2, hits)                          # 1つの列に6つは出す
        self.assertEqual(hits[2].severity, "block")
        self.assertIn("合計は7", hits[2].message)

    def test_ghost_body(self):
        self.assertEqual(rules("ghost_with_body.qmd", "block"), ["ghost-body"])

    def test_images(self):
        self.assertEqual(sorted(rules("image_checks.qmd", "block")), ["hand-count", "image-missing"])
        warnings = [r for r in rules("image_checks.qmd", "warning") if r not in ("type-missing", "audience-detail")]   # 型は test_slide_types で見る
        self.assertEqual(sorted(warnings), ["fig-alt", "image-absolute", "image-alt", "pick-rule"])

    def test_hand_counts_in_image_decks(self):
        deck = lint.parse_deck(ROOT / "tests/fixtures/hand_counts.qmd")
        found = [i for i in lint.check_deck(deck, NG) if i.rule == "hand-count"]
        self.assertEqual(len(found), 1)                      # インライン式・「1枚ずつ」「1枚目」・タイトルは見ない
        self.assertIn("10枚", found[0].message)

    def test_slide_types(self):
        deck = lint.parse_deck(ROOT / "tests/fixtures/slide_types.qmd")
        found = {(i.rule, i.slide.index) for i in lint.check_deck(deck, NG) if i.rule.startswith(("type-", "inline-"))}
        self.assertEqual(found, {("type-markup", 2), ("type-unknown", 3), ("type-multiple", 4),
                                 ("type-missing", 5), ("inline-style", 6)})
        self.assertEqual(sorted(rules("slide_types.qmd", "block")), ["type-multiple", "type-unknown"])
        self.assertIn("種類: pair", lint.title_list(deck))

    def test_undefined_classes_and_cell_fig_size(self):
        deck = lint.parse_deck(ROOT / "tests/fixtures/classes_and_fig_size.qmd")
        found = [(i.rule, i.slide.index, i.message) for i in lint.check_deck(deck, NG)
                 if i.rule in ("class-undefined", "cell-fig-size")]
        self.assertEqual([(r, n) for r, n, _ in found], [("class-undefined", 1), ("cell-fig-size", 2)])
        self.assertIn(".e4", found[0][2])
        self.assertNotIn(".e2", found[0][2])                   # theme/custom.scss にある
        self.assertNotIn("nostretch", found[0][2])             # Quarto の組み込み
        self.assertIn("figsize", found[1][2])

    def test_committed_decks_use_defined_classes(self):
        for qmd in lint.all_decks(ROOT):
            with self.subTest(deck=qmd.parent.name):
                issues = lint.check_deck(lint.parse_deck(qmd), NG)
                self.assertEqual([i.fmt(qmd) for i in issues if i.rule in ("class-undefined", "cell-fig-size")], [])

    def test_committed_decks_choose_types(self):
        for qmd in lint.all_decks(ROOT):
            with self.subTest(deck=qmd.parent.name):
                issues = lint.check_deck(lint.parse_deck(qmd), NG)
                self.assertEqual([i.fmt(qmd) for i in issues if i.rule.startswith("type-")], [])

    def test_decided_by_is_optional_meta(self):
        deck = lint.parse_deck(ROOT / "tests/fixtures/image_checks.qmd")
        self.assertIn("decided-by", deck.meta)
        self.assertIn("決めた人", lint.title_list(deck))



def deck_text(body: str, budget: int = 2, status: str = "approved", action: str = "試す") -> str:
    return (f"---\ntitle: t\n---\n\n<!-- audience: 試し -->\n<!-- action: {action} -->\n<!-- minutes: 3 -->\n"
            f"<!-- budget: {budget} -->\n<!-- status: {status} -->\n\n" + body)


TWO = "## 一つ目の枚は短い事実を述べる\n\n<!-- type: text -->\n\n- 事実\n\n## 二つ目の枚も短い事実を述べる\n\n<!-- type: text -->\n\n- 事実\n"


class Feedback(unittest.TestCase):
    """2026-10-05 の利用者の指摘: <style> を字数に数える、承認後の budget・タイトルの変更、選ぶ枚の図、標本の宣言。"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def write(self, text: str) -> Path:
        path = self.dir / "index.qmd"
        path.write_text(text, encoding="utf-8")
        return path

    def rules(self, path: Path, severity: str, baseline=None) -> list[str]:
        return [i.rule for i in lint.check_deck(lint.parse_deck(path), NG, baseline) if i.severity == severity]

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.dir, check=True, capture_output=True)

    def test_style_blocks_are_not_body_text(self):
        css = "\n".join(f".reveal .pair > div:nth-child({n}) {{ border-left: 6px solid #b35900; padding-left: 24px; }}"
                        for n in range(12))
        path = self.write(deck_text(TWO.replace("- 事実\n\n## 二つ目", f"- 事実\n\n<style>\n{css}\n</style>\n\n## 二つ目", 1)))
        deck = lint.parse_deck(path)
        self.assertNotIn("body-chars", self.rules(path, "block"))
        self.assertEqual(len(deck.slides[0].raw_html), 14)                  # <style>〜</style> は本文に入れない
        self.assertEqual(len(deck.slides[0].body), 1)

    def test_budget_and_titles_changed_after_approval(self):
        path = self.write(deck_text(TWO))
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "approved")
        three = TWO + "## 三つ目の枚を後から足した\n\n<!-- type: text -->\n\n- 事実\n"
        path.write_text(deck_text(three, budget=3), encoding="utf-8")
        base = lint.approved_baseline(path)
        self.assertIsNotNone(base)
        self.assertIn("budget-changed", self.rules(path, "block", base))
        self.assertIn("approved-title-changed", self.rules(path, "warning", base))
        path.write_text(deck_text(three, budget=3) + "\n<!-- reapproved: 本人「3枚目を足してよい」 2026-10-05 -->\n",
                        encoding="utf-8")
        self.assertNotIn("budget-changed", self.rules(path, "block", base))      # 承認し直した記録があれば止めない
        self.assertNotIn("approved-title-changed", self.rules(path, "warning", base))
        path.write_text(deck_text(three, budget=3) + "\n<!-- reapproved: 承認済み -->\n", encoding="utf-8")
        self.assertIn("budget-changed", self.rules(path, "block", base))         # 本人の原文と日付が無い記録は見ない

    def test_choice_deck_needs_evidence_on_the_last_slide(self):
        body = TWO.replace("## 二つ目の枚も短い事実を述べる", "## 案Bを選ぶ")
        path = self.write(deck_text(body, action="案Aと案Bのどちらを採るか選ぶ"))
        self.assertIn("action-evidence", self.rules(path, "warning"))
        table = body.replace("## 案Bを選ぶ\n\n<!-- type: text -->\n\n- 事実",
                             "## 案Bを選ぶ\n\n<!-- type: table -->\n\n| 案 | 誤り |\n|---|---|\n| A | 9 |\n| B | 4 |")
        path.write_text(deck_text(table, action="案Aと案Bのどちらを採るか選ぶ"), encoding="utf-8")
        self.assertNotIn("action-evidence", self.rules(path, "warning"))
        path.write_text(deck_text(body, action="次の資料で試す"), encoding="utf-8")
        self.assertNotIn("action-evidence", self.rules(path, "warning"))   # 選ぶデッキでなければ見ない

    def test_denominator_is_declared_on_every_slide_with_numbers(self):
        body = ('## 人手で分類し直した写真では、誤りが9枚だった {denominator="人手で分類し直した写真"}\n\n'
                "<!-- type: text -->\n\n- 事実\n\n"
                "## 全体の写真では、誤りが30枚だった\n\n<!-- type: text -->\n\n- 事実\n\n"
                "## 日付と出典だけの枚は数字の枚に入れない\n\n<!-- type: text -->\n\n- 2026-09-30 に集計\n\n"
                "[出典: 調査 2024]{.source}\n")
        path = self.write(deck_text(body, budget=3))
        deck = lint.parse_deck(path)
        self.assertEqual(deck.slides[0].denominator, "人手で分類し直した写真")
        self.assertEqual(deck.slides[0].title, "人手で分類し直した写真では、誤りが9枚だった")
        issues = [i for i in lint.check_deck(deck, NG) if i.rule == "denominator-missing"]
        self.assertEqual([i.slide.index for i in issues], [2])
        self.assertIn("標本: 人手で分類し直した写真", lint.title_list(deck))


class Decks(unittest.TestCase):
    def test_committed_decks_pass(self):
        for qmd in lint.all_decks(ROOT):
            with self.subTest(deck=qmd.parent.name):
                issues = lint.check_deck(lint.parse_deck(qmd), NG)
                self.assertEqual([i.fmt(qmd) for i in issues if i.severity == "block"], [])


class Helpers(unittest.TestCase):
    def test_zen_len(self):
        self.assertEqual(lint.zen_len("犬6枚"), 2.5)

    def test_quoted_words_are_not_hedges(self):
        deck = lint.parse_deck(ROOT / "decks/2026-09-30-ai-slides-verbosity/index.qmd")
        self.assertNotIn("hedge", [i.rule for i in lint.check_deck(deck, NG)])


if __name__ == "__main__":
    unittest.main()


class DocumentDensity(unittest.TestCase):
    """density: document のデッキだけ、本文の量の上限を緩め、タイトルの体言止めを許す。宣言の無いデッキは変えない。"""

    BODY = "\n".join(f"- 経理課が{i}日目に保留の項目を確認し、読み誤りを台帳に記録する" for i in range(7))

    def deck(self, density: str) -> list:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "index.qmd"
            p.write_text(f"---\ntitle: 架空\n{density}---\n\n<!-- audience: 経理部 -->\n<!-- action: 読んで承認する -->\n"
                         "<!-- minutes: 5 -->\n<!-- budget: 1 -->\n<!-- status: approved -->\n\n"
                         f"## 請求書の取り込みの手順\n\n<!-- type: text -->\n\n{self.BODY}\n", encoding="utf-8")
            return [(i.severity, i.rule) for i in lint.check_deck(lint.parse_deck(p), NG)]

    def test_default_is_unchanged(self):
        found = self.deck("title-style: sentence\n")
        self.assertIn(("block", "bullets"), found)
        self.assertIn(("block", "title-taigen"), found)

    def test_document_density_relaxes(self):
        found = self.deck("density: document\n")
        self.assertNotIn(("block", "bullets"), found)
        self.assertIn(("warning", "bullets"), found)            # 7つは目標6を超える
        self.assertNotIn(("block", "title-taigen"), found)

    def test_unknown_density_blocks(self):
        self.assertIn(("block", "density"), self.deck("density: dense\n"))


class StandaloneTexts(unittest.TestCase):
    """--standalone: 本編の各枚の見える文だけを1枚1ファイルに（ノート・コメント・コード・付録・表紙は入れない）。"""

    def test_writes_one_file_per_content_slide(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "index.qmd"
            p.write_text("---\ntitle: 架空\n---\n\n<!-- audience: 経理部長（OCR は知らない） -->\n<!-- action: 承認する -->\n"
                         "<!-- minutes: 5 -->\n<!-- budget: 2 -->\n<!-- status: approved -->\n\n## 表紙だけの枚\n\n"
                         "## 請求書は届いた日に OCR で読み取ります\n\n<!-- type: text -->\n\n- 保留の項目だけ経理課が確認する <!-- 内部メモ -->\n\n"
                         "![読み取りの流れ](flow.png)\n\n::: {.notes}\n話す文は入れない\n:::\n\n<!-- appendix -->\n\n## 付録\n\n- 付録は入れない\n",
                         encoding="utf-8")
            deck = lint.parse_deck(p)
            texts = lint.standalone_texts(deck)
            self.assertEqual([s.index for s, _ in texts], [2])              # 表紙と付録は出さない
            text = texts[0][1]
            self.assertIn("聴衆: 経理部長", text)
            self.assertIn("## 請求書は届いた日に OCR で読み取ります", text)
            self.assertIn("- 保留の項目だけ経理課が確認する", text)
            self.assertNotIn("内部メモ", text)
            self.assertNotIn("話す文", text)
            self.assertIn("[画像] 読み取りの流れ", text)
            paths = lint.write_standalone(deck)
            self.assertEqual([q.name for q in paths], ["slide-02.md"])
            self.assertEqual(paths[0].read_text(encoding="utf-8"), text)


class TitleStyle(unittest.TestCase):
    """title-style: short（既定）＝章ラベル＋短い見出し、sentence＝完全文のアクションタイトル。確認型は常に sentence。"""

    def deck(self, front: str, heading: str, extra_meta: str = "") -> list:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "index.qmd"
            p.write_text(f"---\ntitle: 架空\n{front}---\n\n<!-- audience: 経理部 -->\n<!-- action: 読んで承認する -->\n"
                         f"<!-- minutes: 5 -->\n<!-- budget: 1 -->\n<!-- status: approved -->\n{extra_meta}\n"
                         f"## {heading}\n\n<!-- type: text -->\n\n- 経理課が保留の項目を確認する\n", encoding="utf-8")
            deck = lint.parse_deck(p)
            return deck, [(i.severity, i.rule) for i in lint.check_deck(deck, NG)]

    def test_short_is_default_and_needs_kicker(self):
        deck, found = self.deck("", "観測と判定を分ける {kicker=\"設計\"}")
        self.assertEqual(deck.slides[0].kicker, "設計")
        self.assertEqual(deck.slides[0].title, "観測と判定を分ける")
        self.assertNotIn(("block", "title-taigen"), found)            # 体言止めは短い見出しの様式では可
        self.assertNotIn(("block", "kicker-missing"), found)
        # 章ラベルを使うデッキ（1枚でも kicker がある）は、宣言が無くても short。章ラベルの無い枚は block
        _, found = self.deck("", "観測と判定を分ける {kicker=\"設計\"}\n\n<!-- type: text -->\n\n- 事実\n\n## 修正を始める引き金")
        self.assertIn(("block", "kicker-missing"), found)
        self.assertNotIn(("warning", "title-style-undeclared"), found)

    def test_undeclared_deck_without_kickers_keeps_sentence(self):
        """既定が short に変わる前（eb0c6c1）からある、宣言も章ラベルも無いデッキは、上げる前と同じ判定に warning 1件だけ。"""
        _, found = self.deck("", "検査を1回にまとめると待ち時間が半分になる")
        self.assertNotIn(("block", "kicker-missing"), found)
        self.assertNotIn(("block", "title-length"), found)
        self.assertEqual(found.count(("warning", "title-style-undeclared")), 1)
        _, found = self.deck("", "観測と判定の2層")   # sentence の決まり（体言止めの block）は効く
        self.assertIn(("block", "title-taigen"), found)
        _, found = self.deck("title-style: short\n", "検査を1回にまとめると待ち時間が半分になる")   # 宣言すれば short
        self.assertIn(("block", "kicker-missing"), found)
        self.assertNotIn(("warning", "title-style-undeclared"), found)

    def test_undeclared_appendix_only_file_keeps_sentence(self):
        """付録だけの qmd（本編の枚が無い）も、宣言も章ラベルも無ければ sentence で見る（tool-notes-inbox #20）。"""
        _, found = self.deck("", "検査を1回にまとめると待ち時間が半分になる", "<!-- appendix -->")
        self.assertNotIn(("block", "title-length"), found)
        self.assertEqual(found.count(("warning", "title-style-undeclared")), 1)
        # 付録の枚に章ラベルがあれば、今までどおり short
        _, found = self.deck("", "検査を1回にまとめると待ち時間が半分になる {kicker=\"付録\"}", "<!-- appendix -->")
        self.assertIn(("block", "title-length"), found)
        self.assertNotIn(("warning", "title-style-undeclared"), found)

    def test_short_limits(self):
        _, found = self.deck("", "観測と判定を分けて記録し曖昧を状態として扱う設計 {kicker=\"設計\"}")
        self.assertIn(("block", "title-length"), found)
        _, found = self.deck("", "観測と判定を分ける {kicker=\"設計の要点とその根拠の章\"}")
        self.assertIn(("block", "kicker-length"), found)
        _, found = self.deck("", "設計について {kicker=\"設計\"}")
        self.assertIn(("block", "title-label"), found)

    def test_sentence_keeps_old_rules(self):
        _, found = self.deck("title-style: sentence\n", "観測と判定の2層")
        self.assertIn(("block", "title-taigen"), found)
        self.assertNotIn(("block", "kicker-missing"), found)
        _, found = self.deck("title-style: sentence   # 注記\n", "観測と判定を分けると、基準の変更が規則の再導出で済む")
        self.assertNotIn(("block", "title-style"), found)
        _, found = self.deck("title-style: long\n", "観測と判定を分ける {kicker=\"設計\"}")
        self.assertIn(("block", "title-style"), found)

    def test_title_list_and_standalone_show_kicker(self):
        deck, _ = self.deck("", "観測と判定を分ける {kicker=\"設計\"}")
        self.assertIn("設計｜観測と判定を分ける", lint.title_list(deck))
        self.assertIn("## 設計｜観測と判定を分ける", lint.standalone_texts(deck)[0][1])


class HookOwnership(unittest.TestCase):
    """Stop hook は、このセッションが書き換えたデッキだけを止める（同じ作業ツリーの他のセッションの書きかけで止めない）。"""

    def setUp(self):
        import json
        self.json = json
        self.tmp = Path(tempfile.mkdtemp())
        self.decks = []
        for name in ("a-mine", "b-edited", "c-read-only", "d-other"):
            d = self.tmp / "decks" / name
            d.mkdir(parents=True)
            (d / "index.qmd").write_text("x\n", encoding="utf-8")
            self.decks.append(d / "index.qmd")

    def transcript(self, uses: list[tuple[str, dict, str]]) -> Path:
        t = self.tmp / "t.jsonl"
        with t.open("w", encoding="utf-8") as f:
            for name, inp, cwd in uses:
                f.write(self.json.dumps({"type": "assistant", "cwd": cwd, "message": {"content": [
                    {"type": "tool_use", "name": name, "input": inp}]}}, ensure_ascii=False) + "\n")
        return t

    def test_only_decks_this_session_wrote(self):
        mine, edited, read_only, _ = (p.parent for p in self.decks)
        t = self.transcript([
            ("Bash", {"command": "python3 - <<'EOF'\np='index.qmd'; s=open(p).read()\nopen(p,'w').write(s)\nEOF"}, str(mine)),
            ("Edit", {"file_path": str(edited / "index.qmd"), "old_string": "x", "new_string": "y"}, str(self.tmp)),
            ("Bash", {"command": f"grep -n claims {read_only}/index.qmd; awk -F, 'NR>1{{print $1}}' {read_only}/claims.csv 2>/dev/null"},
             str(self.tmp)),
        ])
        got = lint.session_decks(t, self.decks)
        self.assertEqual([p.parent.name for p in got], ["a-mine", "b-edited"])

    def test_session_that_wrote_no_deck_checks_none(self):
        t = self.transcript([("Bash", {"command": "ls"}, str(self.tmp))])
        self.assertEqual(lint.session_decks(t, self.decks), [])

    def test_unreadable_or_unknown_transcript_checks_every_deck(self):
        self.assertIsNone(lint.session_decks(self.tmp / "missing.jsonl", self.decks))
        t = self.tmp / "other-format.jsonl"   # tool_use が1つも読めない（記録の形が変わった）
        t.write_text('{"type": "assistant", "text": "a-mine"}\n', encoding="utf-8")
        self.assertIsNone(lint.session_decks(t, self.decks))

    def test_second_call_on_the_same_stop_is_skipped(self):
        t = self.transcript([])
        session = f"test-{id(self)}"
        self.assertTrue(lint.first_run(session, str(t)))
        self.assertFalse(lint.first_run(session, str(t)))
        with t.open("a", encoding="utf-8") as f:
            f.write("{}\n")
        self.assertTrue(lint.first_run(session, str(t)))


class Motion(unittest.TestCase):
    """motion: true（既定）＝枚を開くと図解の部品が動く／false＝最終状態で出し、段階送りもしない（filters/motion.lua）。"""

    def deck(self, front: str, body: str = "- 経理課が保留の項目を確認する\n") -> tuple:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "index.qmd"
            p.write_text(f"---\ntitle: 架空\n{front}---\n\n<!-- audience: 経理部 -->\n<!-- action: 読んで承認する -->\n"
                         "<!-- minutes: 5 -->\n<!-- budget: 2 -->\n<!-- status: approved -->\n\n"
                         f"## 観測と判定を分ける {{kicker=\"設計\"}}\n\n<!-- type: text -->\n\n{body}", encoding="utf-8")
            deck = lint.parse_deck(p)
            return deck, [(i.severity, i.rule) for i in lint.check_deck(deck, NG)]

    def test_default_is_motion_on(self):
        deck, found = self.deck("")
        self.assertNotIn(("block", "motion"), found)
        self.assertIn("動き: あり", lint.title_list(deck))
        deck, found = self.deck("motion: false   # 配布するので\n")
        self.assertNotIn(("block", "motion"), found)
        self.assertIn("動き: なし", lint.title_list(deck))
        _, found = self.deck("motion: False\n")                     # YAML の真偽値は大文字でもよい
        self.assertNotIn(("block", "motion"), found)

    def test_unknown_value_blocks(self):
        _, found = self.deck("motion: off\n")                       # YAML 1.2（Quarto）では文字列になり、動きが止まらない
        self.assertIn(("block", "motion"), found)

    def test_steps_warn_only_when_motion_off(self):
        cell = "```{python}\n#| output: asis\nprint('<div class=\"fragment\" data-ig-step=\"1\">段</div>')\n```\n"
        _, found = self.deck("", cell)
        self.assertNotIn(("warning", "motion-steps"), found)
        _, found = self.deck("motion: false\n", cell)
        self.assertIn(("warning", "motion-steps"), found)
        _, found = self.deck("motion: false\n", "::: {.nonincremental}\n- 経理課が確認する\n:::\n")
        self.assertNotIn(("warning", "motion-steps"), found)
        _, found = self.deck("motion: false\nincremental: true\n")
        self.assertIn(("warning", "motion-steps"), found)


class UnusedNames(unittest.TestCase):
    """枚を外したあとも一次データを読む計算がセルに残り、データが動いて描画が止まった。"""

    def issues(self, cell: str, body: str = "- 事実\n"):
        d = Path(tempfile.mkdtemp())
        text = deck_text("```{python}\n#| include: false\n" + cell + "\n```\n\n"
                         "## 一つ目の枚は短い事実を述べる\n\n<!-- type: text -->\n\n" + body)
        (d / "index.qmd").write_text(text, encoding="utf-8")
        return [i for i in lint.check_deck(lint.parse_deck(d / "index.qmd"), NG) if i.rule == "unused-name"]

    def test_unused_assignment_and_function(self):
        found = self.issues("import json\nN = 3\nLEFT = json.loads('1')\ndef m(x):\n    return x")
        self.assertEqual(len(found), 1)
        self.assertIn("N、LEFT、m", found[0].message)
        self.assertEqual(found[0].severity, "warning")

    def test_used_in_cell_or_inline_is_quiet(self):
        self.assertEqual(self.issues("N = 3\nassert N == 3"), [])
        self.assertEqual(self.issues("N = 3", body="- 全部で `{python} N` 件\n"), [])
        self.assertEqual(self.issues("_tmp = 1"), [])

    def test_idioms_are_quiet(self):
        """組で受ける代入の使わない片方、読み込むだけで効く import、セルの設定の !expr は数えない。"""
        self.assertEqual(self.issues("import japanize_matplotlib\nfig, ax = (1, 2)\nprint(ax)"), [])
        self.assertEqual(self.issues("W = 6\n#| fig-width: !expr W"), [])


class FeedbackRules(unittest.TestCase):
    """利用者の指摘のまとめ（受信箱 #16）から足した検査。決まりが文書にあるだけでは繰り返されたもの。"""

    HEAD = ("---\ntitle: t\n---\n\n<!-- audience: 経理部 -->\n<!-- audience-knows: 先月の報告書 -->\n"
            "<!-- audience-cares: 締めが遅れないか -->\n<!-- audience-does: 確認する -->\n<!-- action: 確認する -->\n"
            "<!-- minutes: 3 -->\n<!-- budget: 2 -->\n<!-- status: approved -->\n{extra}\n")

    def found(self, body: str, extra: str = "", ng=None, head: str | None = None):
        d = Path(tempfile.mkdtemp())
        text = (head if head is not None else self.HEAD.format(extra=extra)) + body
        (d / "index.qmd").write_text(text, encoding="utf-8")
        return [(i.severity, i.rule) for i in lint.check_deck(lint.parse_deck(d / "index.qmd"), NG if ng is None else ng)]

    def slide(self, title: str, line: str) -> str:
        return f"## {title} {{kicker=\"結論\"}}\n\n<!-- type: text -->\n\n- {line}\n"

    def test_asking_the_reader_to_decide_is_blocked_unless_the_requester_said_so(self):
        body = self.slide("公開の日", "どちらにするかを決めてください")
        self.assertIn(("block", "asks-decision"), self.found(body))
        self.assertNotIn(("block", "asks-decision"), self.found(body, extra="<!-- asks: decide（依頼者「部長に決めてもらう」） -->"))
        self.assertNotIn(("block", "asks-decision"), self.found(self.slide("公開の日", "公開は6月の最後の週にする")))
        self.assertNotIn(("block", "asks-decision"), self.found(self.slide("書き方", "「決めてください」とは書かない")))   # 語の引用

    def test_references_the_audience_may_not_have_seen(self):
        self.assertIn(("warning", "audience-unseen"), self.found(self.slide("直す所", "前回の形で一部を直す")))
        self.assertIn(("warning", "audience-unseen"), self.found(self.slide("直す所", "4/10 の一覧から数えた")))
        self.assertNotIn(("warning", "audience-unseen"), self.found(self.slide("直す所", "注文の一覧の日付を直す")))

    def test_coined_names_need_a_terms_line(self):
        body = self.slide("結果", "P群は表Bより誤りが少ない")
        self.assertIn(("warning", "coined-term"), self.found(body))
        self.assertNotIn(("warning", "coined-term"), self.found(body, extra="<!-- terms: P群＝経理部の月次の区分の名前、表B＝配った帳票の名前 -->"))
        self.assertNotIn(("warning", "coined-term"), self.found(self.slide("結果", "API の応答と CSV の列を直す")))

    def test_ratio_needs_a_count(self):
        self.assertIn(("warning", "ratio-without-count"), self.found(self.slide("結果", "誤りが30%減った")))
        self.assertNotIn(("warning", "ratio-without-count"), self.found(self.slide("結果", "誤りが200件中60件から42件へ、30%減った")))
        self.assertNotIn(("warning", "ratio-without-count"), self.found(self.slide("結果", "誤りが減った")))

    def test_audience_fields(self):
        head = self.HEAD.format(extra="").replace("<!-- audience-cares: 締めが遅れないか -->\n", "")
        self.assertIn(("warning", "audience-detail"), self.found(self.slide("結果", "誤りが減った"), head=head))
        self.assertNotIn(("warning", "audience-detail"), self.found(self.slide("結果", "誤りが減った")))

    def test_workplace_wording(self):
        """職場で使わない言い換え（tool-notes-inbox #22）。12語それぞれに1件、普通の使い方と「」の引用には出ない。"""
        for line in ["結果と照らす", "設定を確かめる", "失敗を知らせる", "受け口に送る", "錠をかける", "置き場に置く",
                     "溜まりが増える", "止まったら動き直す", "上げる先に連絡する", "持ち主に聞く", "失敗した分を流し直す",
                     "試験の画像を見る"]:
            with self.subTest(line=line):
                self.assertEqual(self.found(self.slide("運用", line)).count(("warning", "wording")), 1)
        for line in ["お知らせを出す", "置き場所を決める", "台帳と照らし合わせる", "施錠する", "データが溜まります",
                     "「確かめる」とは書かない", "設定を確認して通知する"]:
            with self.subTest(line=line):
                self.assertNotIn(("warning", "wording"), self.found(self.slide("運用", line)))
        d = Path(tempfile.mkdtemp())
        (d / "sheet.md").write_text("# 見出し\n保存先を確認する\n置き場に置く\n", encoding="utf-8")
        self.assertEqual([(i.rule, i.line) for i in lint.check_text(d / "sheet.md", NG)], [("wording", 3)])

    def test_user_dictionary_blocks_banned_words_and_text_mode_reads_any_file(self):
        d = Path(tempfile.mkdtemp())
        (d / "ng_words.md").write_text("```ng:banned\n使わない語\n```\n", encoding="utf-8")
        old = lint.USER_NG_FILE
        lint.USER_NG_FILE = d / "ng_words.md"
        try:
            ng = lint.load_ng_words()
        finally:
            lint.USER_NG_FILE = old
        self.assertIn("buzzword", ng)      # スキルの辞書に足される
        self.assertIn(("block", "banned-word"), self.found(self.slide("結果", "使わない語で書いた"), ng=ng))
        (d / "sheet.md").write_text("# 見出し\n使わない語がある\nこちらで決めます。前回の案のとおり\n", encoding="utf-8")
        rules = [(i.severity, i.rule, i.line) for i in lint.check_text(d / "sheet.md", ng)]
        self.assertEqual(rules, [("block", "banned-word", 2), ("warning", "tone", 3), ("warning", "audience-unseen", 3)])
