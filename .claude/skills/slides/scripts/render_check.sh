#!/usr/bin/env bash
# quarto render（revealjs）→ Chrome headless で全スライドを 1280x720 の PNG にする。
# 出力: <deck>/_check/slide-NN.png（Read で全枚を目視する）
# 使い方: render_check.sh <deck> [--pdf] [--only N[,M...]]   （index.qmd を含むフォルダ、または .qmd のパス）
#   --pdf: 検収した PNG を1枚1ページにまとめた PDF を <deck>/<フォルダ名>.pdf に書く。文字は選択できないが、
#          画面と同じ見た目になる（?print-pdf は縦長の枚を2ページに分け、ページ数がずれる）
#   --only: スクショを撮る枚を絞る（例 --only 5 や --only 5,13。1 から数える）。1枚につき Chrome を1つ起動するので、
#          直した枚だけを見たいときの待ち時間が減る。既にある PNG は消さずに、指定した枚だけ撮り直す。
#          下端のはみ出しの計測は1回の Chrome で全枚ぶん行うため、絞っても結果は変わらない。
#          検収（全枚の目視）では使わない。直している途中の確認に使う
#
# デッキが Quarto プロジェクト（_quarto.yml を持つフォルダ）の中にあれば、そのプロジェクトで描画する。
# 外にあるときは、このスキルのリポジトリの _quarto.yml・theme・filters で一時プロジェクトを組んで描画し、
# 1つにまとめた HTML をデッキの隣に置く。どちらの経路でも見た目は同じになる。
set -euo pipefail

SKILL_DIR="$(cd -P "$(dirname "$0")/.." && pwd)"   # シンボリックリンク経由でも実体を指す
REPO="$(cd -P "$SKILL_DIR/../../.." && pwd)"       # <repo>/.claude/skills/slides の3つ上

USAGE="usage: render_check.sh <deck> [--pdf] [--only N[,M...]]"
PDF=0
ONLY=""
TARGET=""
while (($#)); do
  case "$1" in
    --pdf) PDF=1 ;;
    --only) ONLY="${2:?--only には枚の番号を渡す（例 --only 5,13）}"; shift ;;
    --only=*) ONLY="${1#--only=}" ;;
    -*) echo "知らないオプション: $1"$'\n'"$USAGE" >&2; exit 1 ;;   # 黙って捨てると、全枚を撮って待たせる
    *) [[ -z "$TARGET" ]] || { echo "デッキは1つだけ渡す: $TARGET と $1"$'\n'"$USAGE" >&2; exit 1; }
       TARGET="$1" ;;
  esac
  shift
done
[[ -n "$TARGET" ]] || { echo "$USAGE" >&2; exit 1; }
[[ -z "$ONLY" || "$ONLY" =~ ^[0-9]+(,[0-9]+)*$ ]] || { echo "--only は 1 から始まる枚の番号をカンマで区切る: $ONLY" >&2; exit 1; }
if [[ -n "$ONLY" && "$PDF" == 1 ]]; then
  echo "--only と --pdf は一緒に使えない（PDF は全枚の PNG からまとめて作る）" >&2; exit 1
fi
if [[ -n "$ONLY" ]]; then   # 05 のような先頭の0を取り、0 を弾く
  norm=""
  IFS=, read -r -a nums <<< "$ONLY"
  for x in "${nums[@]}"; do
    x=$((10#$x))
    [[ "$x" -ge 1 ]] || { echo "--only の枚の番号は 1 から: $ONLY" >&2; exit 1; }
    norm="${norm:+$norm,}$x"
  done
  ONLY="$norm"
fi
[[ -d "$TARGET" ]] && TARGET="$TARGET/index.qmd"
[[ -f "$TARGET" ]] || { echo "not found: $TARGET" >&2; exit 1; }
QMD="$(cd "$(dirname "$TARGET")" && pwd)/$(basename "$TARGET")"
DECK_DIR="$(dirname "$QMD")"
OUT="$DECK_DIR/_check"

# デッキを含む Quarto プロジェクトを上に辿って探す
PROJECT=""
d="$DECK_DIR"
while [[ "$d" != "/" ]]; do
  if [[ -f "$d/_quarto.yml" ]]; then PROJECT="$d"; break; fi
  d="$(dirname "$d")"
done

# Python: $SLIDES_PYTHON → プロジェクトの .venv → スキルのリポジトリの .venv
PY="${SLIDES_PYTHON:-}"
if [[ -z "$PY" || ! -x "$PY" ]]; then
  PY=""
  for c in ${PROJECT:+"$PROJECT/.venv/bin/python"} "$REPO/.venv/bin/python"; do
    if [[ -x "$c" ]]; then PY="$c"; break; fi
  done
fi
[[ -n "$PY" ]] || { echo ".venv がない: (cd $REPO && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt)" \
                     "／別の Python を使うなら SLIDES_PYTHON=/path/to/python" >&2; exit 1; }
export QUARTO_PYTHON="$PY"

CHROME="${CHROME:-}"
if [[ -z "$CHROME" ]]; then
  for c in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
           "/Applications/Chromium.app/Contents/MacOS/Chromium" \
           "$(command -v google-chrome || true)" "$(command -v chromium || true)"; do
    [[ -n "$c" && -x "$c" ]] && CHROME="$c" && break
  done
fi
[[ -n "$CHROME" ]] || { echo "Chrome が見つからない（CHROME=... で指定）" >&2; exit 1; }

TMP_PROJECT=""
LOCK=""
# if で書く（`[[ … ]] && …` だと、空のときの偽が set -e の下で終了コード1になる）
cleanup() {
  if [[ -n "$TMP_PROJECT" ]]; then rm -rf "$TMP_PROJECT"; fi
  if [[ -n "$LOCK" ]]; then rm -rf "$LOCK"; fi
}
trap cleanup EXIT

# 同じデッキ・同じプロジェクトを2つのセッションが同時に描画すると、出力先と _freeze が
# 競合して、空の出力のまま終わったり Chrome が待ち続けたりする。先に走っている方を待つ。
# 前回の記録（imgfig.jsonl）を読む前に取る（待つ間に別の描画が書き換えた記録を読まないため）。
# mkdir は在れば失敗するので、ロックの取り合いに使える（flock は macOS に無い）
LOCK_DIR="${PROJECT:-$DECK_DIR}/.render_check.lock"
for ((t = 0; t < 180; t++)); do
  if mkdir "$LOCK_DIR" 2>/dev/null; then LOCK="$LOCK_DIR"; break; fi
  if [[ "$t" == 0 ]]; then echo "別の描画が走っている（${LOCK_DIR}）。終わるまで待つ…" >&2; fi
  sleep 2
done
if [[ -z "$LOCK" ]]; then
  echo "別の描画が6分たっても終わらない。残骸なら ${LOCK_DIR} を消す" >&2; exit 1
fi

# imgfig の図ごとの大きさは、セルの実行時に IMGFIG_REPORT へ書き出される。
# セルが再実行されなかったとき（freeze で変更なし）は、前回の記録をそのまま使う。
REPORT="$OUT/imgfig.jsonl"
PREV="$(cat "$REPORT" 2>/dev/null || true)"
NEW="$(mktemp)"

# 描画した HTML を、プロジェクトの output-dir の有無にかかわらず見つける
find_html() {  # $1 = プロジェクト根, $2 = 根からの相対パス（.qmd）
  local root="$1" rel="$2" c
  for c in "$root/_output/${rel%.qmd}.html" "$root/${rel%.qmd}.html"; do
    [[ -f "$c" ]] && { echo "$c"; return 0; }
  done
  return 1
}

if [[ -n "$PROJECT" ]]; then
  REL="${QMD#"$PROJECT"/}"
  (cd "$PROJECT" && IMGFIG_REPORT="$NEW" quarto render "$REL" --to revealjs --quiet)
  RENDER_HTML="$(find_html "$PROJECT" "$REL")" || { echo "HTML が出力されていない（${PROJECT}）" >&2; exit 1; }
  HTML="$RENDER_HTML"
else
  # プロジェクトの外。スキルのリポジトリの設定で一時プロジェクトを組む
  for f in "$REPO/_quarto.yml" "$REPO/_brand.yml" "$REPO/theme" "$REPO/filters"; do
    [[ -e "$f" ]] || { echo "描画に要る資材が無い: $f" >&2; exit 1; }
  done
  TMP_PROJECT="$(mktemp -d)"
  cp "$REPO/_quarto.yml" "$TMP_PROJECT/_quarto.yml"
  ln -s "$REPO/theme" "$TMP_PROJECT/theme"
  ln -s "$REPO/filters" "$TMP_PROJECT/filters"
  # 色・書体の正本（theme/*.scss が $brand-* を使う）
  ln -s "$REPO/_brand.yml" "$TMP_PROJECT/_brand.yml"
  # デッキの ../../.claude/skills/slides/scripts からの import（imgfig・figs）も通るようにする
  ln -s "$REPO/.claude" "$TMP_PROJECT/.claude"
  # デッキはリンクではなくコピーで入れる。リンクだと Quarto が実体の位置を見てプロジェクト外と判断し、
  # _quarto.yml（テーマとフィルタ）が当たらないまま単独描画になる。
  mkdir -p "$TMP_PROJECT/decks"
  cp -R "$DECK_DIR" "$TMP_PROJECT/decks/$(basename "$DECK_DIR")"
  rm -rf "$TMP_PROJECT/decks/$(basename "$DECK_DIR")/_check"
  REL="decks/$(basename "$DECK_DIR")/$(basename "$QMD")"
  # 外に置くデッキは1つにまとめた HTML にする（デッキの隣に資材のフォルダを作らない）
  (cd "$TMP_PROJECT" && IMGFIG_REPORT="$NEW" quarto render "$REL" --to revealjs --quiet -M embed-resources:true)
  RENDER_HTML="$(find_html "$TMP_PROJECT" "$REL")" || { echo "HTML が出力されていない（一時プロジェクト）" >&2; exit 1; }
  HTML="${QMD%.qmd}.html"
  # Quarto が一時プロジェクトの _output ではなく入力の隣へ出す場合もあるため、同じファイルならコピーしない
  if [[ "$(cd "$(dirname "$RENDER_HTML")" && pwd -P)/$(basename "$RENDER_HTML")" != "$(cd "$DECK_DIR" && pwd -P)/$(basename "$HTML")" ]]; then
    cp "$RENDER_HTML" "$HTML"
  fi
  echo "HTML -> ${HTML}（1つにまとめた形）"
fi

# どの版の tool-slides（テーマ・部品）で描いたかを記録に残す（別の保存先のデッキで、古い版のまま描いていても気づけるように）
echo "tool-slides: ${REPO} @ $(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo '(git なし)') / quarto $(quarto --version 2>/dev/null)"
# スキルが大元（origin/main）より遅れていると、大元で直した決まりや検査が届かない。遅れていれば通知する。
# 数えるのは手元にある origin/main。取り直し（fetch）は週に1回まで、裏で走らせて待たない（結果は次の回から効く。
# ネットワークが無ければ黙る）。SLIDES_NO_FETCH=1 で取り直さない
if git -C "$REPO" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  BR="$(git -C "$REPO" rev-parse --abbrev-ref HEAD 2>/dev/null || true)"
  BEHIND="$(git -C "$REPO" rev-list --count HEAD..origin/main 2>/dev/null || echo 0)"
  if [[ "$BEHIND" -gt 0 ]]; then
    echo "WARNING tool-slides が origin/main より ${BEHIND} コミット遅れている（(cd $REPO && git pull) で更新する。大元で直した決まりが届いていない）"
  fi
  if [[ -n "$BR" && "$BR" != "main" && "$BR" != "HEAD" ]]; then
    echo "NOTE tool-slides の作業ツリーが main でないブランチ（${BR}）にいる"
  fi
  STAMP="$(git -C "$REPO" rev-parse --absolute-git-dir 2>/dev/null)/slides_last_fetch"
  if [[ "${SLIDES_NO_FETCH:-0}" != 1 && -z "$(find "$STAMP" -mtime -7 2>/dev/null)" ]]; then
    touch "$STAMP" 2>/dev/null || true
    (git -C "$REPO" fetch --quiet origin main >/dev/null 2>&1 &) || true
  fi
fi
if [[ -z "$ONLY" ]]; then rm -rf "$OUT"; fi   # --only は既にある PNG を残す（撮り直すのは指定した枚だけ）
mkdir -p "$OUT"
if [[ -s "$NEW" ]]; then cp "$NEW" "$REPORT"; elif [[ -n "$PREV" ]]; then printf '%s\n' "$PREV" > "$REPORT"; fi
# スライド数 = タイトルスライド + 各 section.slide（縦スタックは使わない前提）
N=$(grep -oE '<section[^>]*class="[^"]*(quarto-title-block|slide level)' "$HTML" | wc -l | tr -d ' ')
[[ "$N" -gt 0 ]] || { echo "スライドが見つからない" >&2; exit 1; }
# 図解型の部品（parts.*、theme/motion-gsap.html）は枚を開いたときに動くので、スクショ用の写しでは動かさず最終状態で描かせる
# （描画した HTML はそのまま。写しは同じフォルダに置いて相対パスの資材を共有し、撮り終えたら消す）
STATIC_HTML="${HTML%.html}.__static.html"
"$PY" - "$HTML" "$STATIC_HTML" <<'PYEOF'
import sys
src, dst = sys.argv[1], sys.argv[2]
html = open(src, encoding="utf-8").read()
i = html.find("<head>")
tag = "<script>window.SLIDES_STATIC = true;</script>"
open(dst, "w", encoding="utf-8").write(html[:i + 6] + tag + html[i + 6:] if i >= 0 else tag + html)
PYEOF
shots=0
for ((i = 0; i < N; i++)); do
  if [[ -n "$ONLY" ]] && [[ ",$ONLY," != *",$((i + 1)),"* ]]; then continue; fi
  "$CHROME" --headless=new --disable-gpu --hide-scrollbars --window-size=1280,720 \
    --run-all-compositor-stages-before-draw --virtual-time-budget=8000 \
    --screenshot="$OUT/slide-$(printf %02d $((i + 1))).png" "file://$STATIC_HTML#/$i" >/dev/null 2>&1 &
  shots=$((shots + 1))
  if (( shots % 4 == 0 )); then wait; fi   # 並列は4本まで（i ではなく撮った枚数で数える）
done
wait
rm -f "$STATIC_HTML"
if [[ -n "$ONLY" ]]; then
  # 全角文字が続く位置は ${…} で囲む（$OUT（ だと「OUT（」という名前として読まれる）
  echo "$shots/$N slides -> ${OUT}（--only ${ONLY}。他の枚の PNG は前のまま）"
  IFS=, read -r -a nums <<< "$ONLY"
  for x in "${nums[@]}"; do
    if [[ "$x" -gt "$N" ]]; then echo "WARNING --only の ${x} に当たる枚が無い（この資料は ${N} 枚）" >&2; fi
  done
else
  echo "$N slides -> $OUT"
fi
ls "$OUT"/slide-*.png

# 本文が下端を越える枚と、本文が出典行・確認点の帯（position: absolute の要素）に重なる枚を測る（図の高さを手で決めると、本文が1行増えたときに後から溢れる）。
# 描画した HTML の隣に計測用の写しを置き、Chrome headless の --dump-dom で各スライドの下端の位置を受け取る。
LAYOUT_HTML="${HTML%.html}.__layout.html"
"$PY" - "$HTML" "$LAYOUT_HTML" <<'PYEOF'
import sys
src, dst = sys.argv[1], sys.argv[2]
js = r"""<script>
window.addEventListener('load', function () {
  // 帯（出典 .source・確認点 .check など、position: absolute で置いた要素）と、流れて並ぶ本文（段落・表・図）が
  // 重なる量と、本文の下端を測る。Web フォントの読み込み前に測ると折り返しが変わるため、fonts.ready を待つ。
  var FLOW = 'img, p, li, table, td, th, pre, h2, h3, figure, blockquote, dl, svg, canvas, video, iframe, .cell-output-display';
  function run() {
    var H = Reveal.getConfig().height, out = [];
    Reveal.getSlides().forEach(function (s, i) {
      Reveal.slide(i);
      var scale = Reveal.getScale(), top = document.querySelector('.reveal .slides').getBoundingClientRect().top;
      var y = function (v) { return (v - top) / scale; };
      var bands = [];
      s.querySelectorAll('*').forEach(function (el) {
        if (el.closest('aside.notes') || getComputedStyle(el).position !== 'absolute') return;
        if (bands.some(function (b) { return b.el.contains(el); })) return;   // 帯の中の要素は帯の一部
        var r = el.getBoundingClientRect(); if (!r.height || !r.width) return;
        var cls = (el.className && el.className.baseVal === undefined ? el.className : '').trim().split(/\s+/)[0];
        bands.push({el: el, r: r, name: cls ? '.' + cls : el.tagName.toLowerCase()});
      });
      var bottom = 0, hits = {}, imgs = [];
      s.querySelectorAll(FLOW).forEach(function (el) {
        if (el.closest('aside.notes')) return;
        if (bands.some(function (b) { return b.el === el || b.el.contains(el) || el.contains(b.el); })) return;
        var r = el.getBoundingClientRect(); if (!r.height) return;
        bottom = Math.max(bottom, y(r.bottom));
        bands.forEach(function (b) {
          var dy = Math.min(r.bottom, b.r.bottom) - Math.max(r.top, b.r.top);
          if (dy > 2 && r.left < b.r.right && r.right > b.r.left) hits[b.name] = Math.max(hits[b.name] || 0, dy / scale);
        });
      });
      s.querySelectorAll('img').forEach(function (im) {
        if (!im.closest('aside.notes')) imgs.push(Math.round(im.getBoundingClientRect().height / scale));
      });
      // D2 の図（parts.flow）の文字の、スライド上での大きさ（px）。横に箱が多い図は縮んで文字が小さくなる
      var flowFont = 0;
      s.querySelectorAll('.ig-draw > svg').forEach(function (svg) {
        var vb = (svg.getAttribute('viewBox') || '').split(/\s+/).map(Number), t = svg.querySelector('text');
        if (vb.length < 4 || !vb[2] || !t) return;
        var fs = parseFloat(t.style.fontSize || getComputedStyle(t).fontSize) || 30;
        var px = fs * svg.getBoundingClientRect().width / scale / vb[2];
        flowFont = flowFont ? Math.min(flowFont, px) : px;
      });
      Object.keys(hits).forEach(function (k) { hits[k] = Math.round(hits[k]); });
      out.push({n: i + 1, bottom: Math.round(bottom), height: H, overlaps: hits, imgs: imgs, flowFont: Math.round(flowFont)});
    });
    document.body.setAttribute('data-layout', JSON.stringify(out));
  }
  function start() { (document.fonts ? document.fonts.ready : Promise.resolve()).then(run); }
  if (Reveal.isReady()) { start(); } else { Reveal.on('ready', start); }
});
</script>"""
html = open(src, encoding="utf-8").read()
i = html.rfind("</body>")
open(dst, "w", encoding="utf-8").write(html[:i] + js + html[i:] if i >= 0 else html + js)
PYEOF
"$CHROME" --headless=new --disable-gpu --hide-scrollbars --window-size=1280,720 \
  --run-all-compositor-stages-before-draw --virtual-time-budget=8000 --dump-dom "file://$LAYOUT_HTML" 2>/dev/null \
  | "$PY" -c '
import html, json, re, sys
m = re.search(r"data-layout=\"([^\"]*)\"", sys.stdin.read())
if not m:
    print("（下端のはみ出しは測れなかった。スクショで確認する）")
    sys.exit(0)
bad = 0
for r in json.loads(html.unescape(m.group(1))):
    num, ff = r["n"], r.get("flowFont", 0)
    if 0 < ff < 20:
        print(f"WARNING スライド{num}: 図（parts.flow）の文字が約{ff}px と小さい（本文の部品は22〜28px）。"
              "横に並ぶ箱を減らすか、先頭に direction: down を書いて縦に並べる")
    over_edge = r["bottom"] - r["height"]
    band, band_over = max(r["overlaps"].items(), key=lambda kv: kv[1], default=("", 0))
    over = max(over_edge, band_over)
    if over <= 8:      # 数px は図の余白の重なり。小さいものは通知しない
        continue
    bad += 1
    if over_edge >= band_over:
        where = f"下端を約{over_edge}px 越えている"
    else:
        name = {".source": "出典行", ".check": "確認点の帯"}.get(band, f"帯（{band}）")
        where = f"{name}に約{band_over}px 重なっている（図の下の余白のこともあるので、スクショで読めるか確認する）"
    tall = max(r["imgs"] or [0])
    if tall > over:
        k = (tall - over) / tall
        fix = f"図（高さ約{tall}px）を約{k:.2f}倍にすると収まる（imgfig の図なら max_height_in を今の値×{k:.2f}、matplotlib の図なら figsize の高さを同じ割合で縮める）"
    else:
        fix = "箇条書きか表を減らすか、本文をノートへ移す"
    num = r["n"]
    print(f"WARNING スライド{num}: 本文が{where}。{fix}")
print(f"本文の溢れ・帯との重なり: {bad} 枚")
'
rm -f "$LAYOUT_HTML"

# 画像を並べた図（imgfig）の、スライド上での1枚の大きさの目安
if [[ -s "$REPORT" ]]; then
  "$PY" - "$REPORT" <<'PYEOF'
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
rows = [r for r in rows if r.get("thumbs")]
if rows:
    print("画像の図: スライド上での1枚の大きさの目安（150px 以上が見やすい。100px 未満は何が写っているかが読めない）")
for n, r in enumerate(rows, 1):
    size = f"約{r['px']}px" if r["px"] == r["px_tall"] else f"約{r['px']}px（bullets を置かなければ約{r['px_tall']}px）"
    note = ""
    if r["px_tall"] < 100:
        note = "  ← 小さい: 見せる枚数を減らす（pick）か、図を分ける。全数は appendix に回せる"
    elif r["px"] < 100:
        note = "  ← bullets を置くと小さい: bullets を減らすか、見せる枚数を減らす"
    print(f"  図{n}: {r['thumbs']}枚 {size}{note}")
PYEOF
fi

# 図の写真ごとの説明・群の見出しを、確認の表（data/look.csv: id, classes, note）と照合する
if [[ -s "$REPORT" && -f "$DECK_DIR/data/look.csv" ]]; then
  "$PY" "$(dirname "$0")/imgfig.py" check-look --report "$REPORT" --look "$DECK_DIR/data/look.csv" --html "$HTML" --qmd "$QMD"
elif [[ -s "$REPORT" ]] && grep -q '"captions": \[{' "$REPORT"; then
  echo "WARNING 写真の図があるが data/look.csv が無い（元の写真で確認した、写っている対象の表を作る）"
fi

# 図のファイルサイズ（公開ページの重さ）。写真を並べた図は PNG だと1枚1MBを超える
FIG_DIR="${RENDER_HTML%.html}_files/figure-revealjs"
if [[ -d "$FIG_DIR" ]]; then
  echo "figures: $(du -sk "$FIG_DIR" | cut -f1) KB"
  find "$FIG_DIR" -type f -size +1024k | while read -r f; do
    echo "WARNING 図が1MBを超える: $(basename "$f")（写真の図はデッキの YAML に fig-format: jpeg と fig-dpi: 200 を書く）"
  done
fi

# 検収した PNG から PDF を作る（--pdf）。画面と同じ見た目・同じ枚数になる
if [[ "$PDF" == 1 ]]; then
  if grep -qE '\.scrollable\b|scrollable:[[:space:]]*true' "$QMD"; then
    echo "WARNING 縦にスクロールする枚（.scrollable）がある。この PDF は1枚を 1280x720 の1ページにまとめるので、下が切れる。枚を分けるか、全部を載せたいなら quarto の PDF 出力を使う"
  fi
  PDF_OUT="$DECK_DIR/$(basename "$DECK_DIR").pdf"
  "$PY" - "$OUT" "$PDF_OUT" <<'PYEOF'
import sys
from pathlib import Path
from PIL import Image
pngs = sorted(Path(sys.argv[1]).glob("slide-*.png"))
pages = [Image.open(p).convert("RGB") for p in pngs]
pages[0].save(sys.argv[2], save_all=True, append_images=pages[1:], resolution=96)
print(f"PDF -> {sys.argv[2]}（{len(pages)} ページ。検収した PNG をまとめたもの）")
PYEOF
fi
