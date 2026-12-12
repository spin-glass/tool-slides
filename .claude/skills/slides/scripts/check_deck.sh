#!/usr/bin/env bash
# デッキの検査を1回で回す: （prepare.py）→ lint → 描画と全枚のスクショ（render_check.sh）。
# 使い方: check_deck.sh <deck> [--prepare] [--only N[,M...]] [--pdf]
#   <deck>     index.qmd を含むフォルダ、または .qmd のパス
#   --prepare  デッキのフォルダの prepare.py（一次データ → data/*.csv の集計）を先に走らせる。
#              一次データが変わったときだけ付ける。qmd は data/ を読むだけにしておく
#   --only/--pdf は render_check.sh にそのまま渡す
# lint に block があれば描画しない（修正してから回す）。終わったら _check/slide-*.png を全枚 Read で見る。
set -euo pipefail

HERE="$(cd -P "$(dirname "$0")" && pwd)"
REPO="$(cd -P "$HERE/../../../.." && pwd)"   # <repo>/.claude/skills/slides/scripts の4つ上
USAGE="usage: check_deck.sh <deck> [--prepare] [--only N[,M...]] [--pdf]"
PREPARE=0
PASS=()   # render_check.sh に渡す引数
TARGET=""
while (($#)); do
  case "$1" in
    --prepare) PREPARE=1 ;;
    --only) PASS+=(--only "${2:?--only には枚の番号を渡す（例 --only 5,13）}"); shift ;;
    --only=*|--pdf) PASS+=("$1") ;;
    -*) echo "知らないオプション: $1"$'\n'"$USAGE" >&2; exit 1 ;;
    *) [[ -z "$TARGET" ]] || { echo "デッキは1つだけ渡す: $TARGET と $1"$'\n'"$USAGE" >&2; exit 1; }
       TARGET="$1" ;;
  esac
  shift
done
[[ -n "$TARGET" ]] || { echo "$USAGE" >&2; exit 1; }
QMD="$TARGET"
[[ -d "$QMD" ]] && QMD="$QMD/index.qmd"
if [[ ! -f "$QMD" && -d "$TARGET" ]]; then   # index.qmd 以外の名前のデッキ（フォルダに .qmd が1つだけ）
  n="$(find "$TARGET" -maxdepth 1 -name '*.qmd' ! -name '_*' | wc -l | tr -d ' ')"   # mapfile は macOS の bash 3.2 に無い
  [[ "$n" == 1 ]] || { echo "フォルダに .qmd が ${n} 個ある。.qmd のパスで渡す" >&2; exit 1; }
  QMD="$(find "$TARGET" -maxdepth 1 -name '*.qmd' ! -name '_*')"
fi
[[ -f "$QMD" ]] || { echo "not found: $QMD" >&2; exit 1; }
DECK_DIR="$(cd "$(dirname "$QMD")" && pwd)"
T0=$SECONDS

if [[ "$PREPARE" == 1 ]]; then
  [[ -f "$DECK_DIR/prepare.py" ]] || { echo "--prepare: $DECK_DIR/prepare.py が無い" >&2; exit 1; }
  # Python は render_check.sh と同じ順に探す: $SLIDES_PYTHON → プロジェクトの .venv → スキルのリポジトリの .venv
  PY="${SLIDES_PYTHON:-}"
  if [[ -z "$PY" || ! -x "$PY" ]]; then
    PY=""
    d="$DECK_DIR"
    while [[ "$d" != "/" ]]; do
      if [[ -f "$d/_quarto.yml" && -x "$d/.venv/bin/python" ]]; then PY="$d/.venv/bin/python"; break; fi
      d="$(dirname "$d")"
    done
    if [[ -z "$PY" && -x "$REPO/.venv/bin/python" ]]; then PY="$REPO/.venv/bin/python"; fi
  fi
  [[ -n "$PY" ]] || { echo ".venv がない: (cd $REPO && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt)" \
                       "／別の Python を使うなら SLIDES_PYTHON=/path/to/python" >&2; exit 1; }
  echo "== prepare.py（$PY）"
  (cd "$DECK_DIR" && "$PY" prepare.py)
  if git -C "$DECK_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    # 集計が変わった表を示す（空なら前と同じ）。新しく作られた表（未追跡）も出す
    git -C "$DECK_DIR" --no-pager diff --stat -- data/ || true
    git -C "$DECK_DIR" ls-files --others --exclude-standard -- data/ | sed 's/^/new  /' || true
  fi
fi

echo "== lint"
set +e
python3 "$HERE/lint_slides.py" "$QMD"
LINT=$?
set -e
if [[ "$LINT" != 0 ]]; then
  echo "lint に block がある。修正してから回す（描画はしていない）" >&2
  exit "$LINT"
fi

echo "== render_check"
"$HERE/render_check.sh" "$QMD" ${PASS[@]+"${PASS[@]}"}
echo "== 完了（$((SECONDS - T0))秒）。_check/slide-*.png を全枚 Read で見る"
