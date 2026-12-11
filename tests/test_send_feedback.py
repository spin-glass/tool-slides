"""send_feedback.py（改善点を作者に送る）の検査と送信を、手元の HTTP サーバーに向けて確認する。外には送らない。

    python3 -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import socket
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / ".claude/skills/slides/scripts"))
import send_feedback as sf  # noqa: E402


class BuildPayload(unittest.TestCase):
    def test_minimal_and_full(self):
        self.assertEqual(sf.build_payload("  本文\r\n2行目  "), {"target": "tool-slides", "body": "本文\n2行目"})
        p = sf.build_payload("本文", " lint_slides.py の\n title-length ", "1d2b1c7-dirty")
        self.assertEqual(p, {"target": "tool-slides", "body": "本文", "location": "lint_slides.py の title-length", "version": "1d2b1c7-dirty"})

    def test_limits_count_code_points(self):
        self.assertEqual(len(sf.build_payload("𠮷" * sf.MAX_BODY_CHARS)["body"]), sf.MAX_BODY_CHARS)
        with self.assertRaises(ValueError):
            sf.build_payload("あ" * (sf.MAX_BODY_CHARS + 1))
        with self.assertRaises(ValueError):
            sf.build_payload("本文", "あ" * (sf.MAX_LOCATION_CHARS + 1))

    def test_rejects_empty_body_and_bad_version(self):
        with self.assertRaises(ValueError):
            sf.build_payload(" \n ")
        for bad in ["1d2b1c7`\n@someone", "<!-- x -->", "a" * (sf.MAX_VERSION_CHARS + 1), "版1"]:
            with self.assertRaises(ValueError, msg=bad):
                sf.build_payload("本文", version=bad)
        self.assertEqual(sf.build_payload("本文", version="v1.2-3-gabc1234 (main)")["version"], "v1.2-3-gabc1234 (main)")

    def test_repo_version_of_this_repository(self):
        self.assertRegex(sf.repo_version(ROOT / ".claude/skills/slides/scripts"), r"^[0-9a-zA-Z.\-]+$")
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sf.repo_version(Path(d)), "")


class _Inbox(BaseHTTPRequestHandler):
    """エンドポイントの代わり。受けた JSON を覚え、決めた状態コードと message を返す"""
    received: list = []
    reply = (201, {"ok": True, "message": "送信しました。ありがとうございます"})

    def do_POST(self):  # noqa: N802
        n = int(self.headers.get("content-length", 0))
        type(self).received.append((self.headers.get("content-type"), json.loads(self.rfile.read(n))))
        status, data = type(self).reply
        raw = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


class SendAndMain(unittest.TestCase):
    def setUp(self):
        _Inbox.received = []
        _Inbox.reply = (201, {"ok": True, "message": "送信しました。ありがとうございます"})
        self.server = HTTPServer(("127.0.0.1", 0), _Inbox)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.endpoint = f"http://127.0.0.1:{self.server.server_port}/api/feedback"
        self.tmp = tempfile.TemporaryDirectory()
        self.body = Path(self.tmp.name) / "feedback.md"
        self.body.write_text("lint が誤って block する。\n再現: 見出しに全角の括弧", encoding="utf-8")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sf.main(["--endpoint", self.endpoint, *args])
        return code, out.getvalue(), err.getvalue()

    def test_sends_json_with_version(self):
        code, out, _ = self.run_main("--body-file", str(self.body), "--location", "lint_slides.py")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "201 送信しました。ありがとうございます")
        content_type, payload = _Inbox.received[0]
        self.assertEqual(content_type, "application/json")
        self.assertEqual(payload["target"], "tool-slides")
        self.assertEqual(payload["location"], "lint_slides.py")
        self.assertEqual(payload["body"], "lint が誤って block する。\n再現: 見出しに全角の括弧")
        self.assertEqual(payload["version"], sf.repo_version(ROOT))   # 版はこのリポジトリから自動で付く

    def test_accepted_before_is_success_and_rejection_is_failure(self):
        _Inbox.reply = (200, {"ok": True, "message": "送信しました（受付済み）"})
        self.assertEqual(self.run_main("--body-file", str(self.body))[0], 0)
        _Inbox.reply = (400, {"ok": False, "message": "target は tool-slides のどれかにしてください"})
        code, out, _ = self.run_main("--body-file", str(self.body), "--version", "")
        self.assertEqual(code, 1)
        self.assertIn("400 target は", out)
        self.assertNotIn("version", _Inbox.received[-1][1])            # --version "" なら版を付けない

    def test_dry_run_prints_json_and_does_not_send(self):
        code, out, _ = self.run_main("--body-file", str(self.body), "--version", "abc1234", "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out), {"target": "tool-slides", "body": "lint が誤って block する。\n再現: 見出しに全角の括弧", "version": "abc1234"})
        self.assertEqual(_Inbox.received, [])

    def test_invalid_input_is_not_sent(self):
        self.body.write_text("  ", encoding="utf-8")
        code, _, err = self.run_main("--body-file", str(self.body))
        self.assertEqual(code, 2)
        self.assertIn("本文が空です", err)
        self.assertEqual(_Inbox.received, [])
        code, _, err = self.run_main("--body-file", str(Path(self.tmp.name) / "none.md"))
        self.assertEqual(code, 2)

    def test_unreachable_endpoint(self):
        with socket.socket() as sock:                         # 空いているポートを取って閉じる＝誰も待っていない
            sock.bind(("127.0.0.1", 0))
            self.endpoint = f"http://127.0.0.1:{sock.getsockname()[1]}/api/feedback"
        code, _, err = self.run_main("--body-file", str(self.body))
        self.assertEqual(code, 1)
        self.assertIn("送れませんでした", err)


if __name__ == "__main__":
    unittest.main()
