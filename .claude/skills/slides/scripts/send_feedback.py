#!/usr/bin/env python3
"""send_feedback.py — tool-slides の不具合・改善点を作者に送る。認証は要らない。

送り先は notes.spin-glass.dev の JSON のエンドポイント（target: tool-slides）。作者の非公開の受信箱に入り、公開されない。
トークンやログインを置けない端末からも、標準ライブラリだけで送れる。

    python3 ~/.claude/skills/slides/scripts/send_feedback.py --location "lint_slides.py の title-length" --body-file feedback.md
    python3 ~/.claude/skills/slides/scripts/send_feedback.py --body-file feedback.md --dry-run   # 送らずに JSON を出す

版（version）は、このスクリプトのある git リポジトリの `git describe --always --dirty` を自動で付ける（--version で上書き）。
Python から送れない環境（社内の証明書など）では、--dry-run の出力をファイルに書いて curl で送る:

    python3 .../send_feedback.py --body-file feedback.md --dry-run > feedback.json
    curl -sS -X POST https://notes.spin-glass.dev/api/feedback -H 'content-type: application/json' --data-binary @feedback.json

終了コード: 0 = 受付（201）または同じ内容を受付済み（200）、1 = 断られた・届かなかった、2 = 入力の誤り（送っていない）。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ENDPOINT = "https://notes.spin-glass.dev/api/feedback"
TARGET = "tool-slides"
# エンドポイントの上限と同じ値（字数はコードポイントで数える）
MAX_BODY_CHARS = 30000
MAX_LOCATION_CHARS = 200
MAX_VERSION_CHARS = 100
# エンドポイント（JavaScript）の \w は ASCII だけなので、ここも ASCII に限る
VERSION_RE = re.compile(r"^[\w.\-+/:@() ]+$", re.ASCII)


def repo_version(path: Path) -> str:
    """path を含む git リポジトリの版。git が無い・リポジトリでないときは空文字"""
    try:
        out = subprocess.run(["git", "-C", str(path), "describe", "--always", "--dirty"],
                             capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def build_payload(body: str, location: str = "", version: str = "") -> dict:
    """エンドポイントに送る JSON。エンドポイントと同じ検査をして、通らなければ ValueError"""
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body:
        raise ValueError("本文が空です")
    if len(body) > MAX_BODY_CHARS:
        raise ValueError(f"本文は {MAX_BODY_CHARS:,} 字以内にしてください（いま {len(body):,} 字）")
    location = " ".join(location.split())
    if len(location) > MAX_LOCATION_CHARS:
        raise ValueError(f"該当箇所は {MAX_LOCATION_CHARS} 字以内にしてください（いま {len(location)} 字）")
    version = version.strip()
    if version and (len(version) > MAX_VERSION_CHARS or not VERSION_RE.match(version)):
        raise ValueError(f"版は {MAX_VERSION_CHARS} 字以内で、英数字と . - _ + / : @ ( ) と空白だけにしてください: {version!r}")
    payload = {"target": TARGET, "body": body}
    if location:
        payload["location"] = location
    if version:
        payload["version"] = version
    return payload


def send(payload: dict, endpoint: str = ENDPOINT, timeout: float = 30) -> tuple[int, str]:
    """送って（HTTP の状態コード, エンドポイントの message）を返す"""
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"content-type": "application/json", "user-agent": "tool-slides-send-feedback"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            status, raw = res.status, res.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        message = json.loads(raw or b"{}").get("message", "")
    except (ValueError, AttributeError):
        message = raw[:200].decode("utf-8", "replace")
    return status, message


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="tool-slides の不具合・改善点を作者に送る（認証なし。内容は公開されない）")
    ap.add_argument("--body-file", required=True, help="本文のファイル（Markdown 可）。- なら標準入力")
    ap.add_argument("--location", default="", help=f"該当箇所（スキル名・ファイル名・コマンドなど。{MAX_LOCATION_CHARS} 字まで）")
    ap.add_argument("--version", default=None, help="使っている版。省略すると、このスクリプトのある git リポジトリの版")
    ap.add_argument("--dry-run", action="store_true", help="送らずに、送る JSON を標準出力に出す")
    ap.add_argument("--endpoint", default=ENDPOINT, help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    try:
        body = sys.stdin.read() if args.body_file == "-" else Path(args.body_file).read_text(encoding="utf-8")
    except OSError as e:
        print(f"本文のファイルを読めません: {e}", file=sys.stderr)
        return 2
    version = args.version if args.version is not None else repo_version(Path(__file__).resolve().parent)
    try:
        payload = build_payload(body, args.location, version)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 2

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    try:
        status, message = send(payload, args.endpoint)
    except (urllib.error.URLError, OSError) as e:
        print(f"送れませんでした（{e}）。--dry-run の出力を curl で送る方法は、このファイルの冒頭を参照", file=sys.stderr)
        return 1
    print(f"{status} {message}")
    return 0 if status in (200, 201) else 1


if __name__ == "__main__":
    sys.exit(main())
