#!/usr/bin/env python3
"""Suite de verificación local para MyKOS-Bla (zero dependencias externas)."""

from __future__ import annotations

import hashlib
import http.client
import io
import json
import re
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from unittest import mock
import uuid
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bootstrap  # noqa: E402
import server  # noqa: E402
import tools_alexa as ta  # noqa: E402


class DummyEngine:
    model_name = "test-model"
    phonon_ready = True
    voices_catalog = []
    llama_proc = None
    speech_proc = None
    hist_lock = threading.Lock()
    turn_lock = threading.Lock()
    history: list = []


class TestServerHardening(unittest.TestCase):
    def setUp(self):
        self.token = uuid.uuid4().hex
        self.lifecycle = {
            "lock": threading.Lock(),
            "clients": {},
            "ever_connected": False,
            "empty_since": None,
            "shutting_down": False,
            "httpd": None,
            "token": self.token,
            "trigger_shutdown": lambda reason="": None,
        }
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(DummyEngine(), self.lifecycle))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def _req(self, method: str, path: str, headers: dict | None = None, body: bytes = b"", omit_host: bool = False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        conn.putrequest(method, path, skip_host=True)
        hdrs = {} if omit_host else {"Host": f"127.0.0.1:{self.port}"}
        if headers:
            hdrs.update(headers)
        if body:
            hdrs["Content-Length"] = str(len(body))
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.endheaders(body)
        resp = conn.getresponse()
        data = resp.read()
        res_hdrs = dict(resp.getheaders())
        conn.close()
        return resp.status, res_hdrs, data

    def test_host_and_origin_guard(self):
        st, _, _ = self._req("GET", "/api/status", omit_host=True)
        self.assertEqual(st, 403)
        st, _, _ = self._req("GET", "/api/status", {"Host": f"evil.com:{self.port}"})
        self.assertEqual(st, 403)
        st, _, _ = self._req("GET", "/api/status", {"Origin": "https://evil.com"})
        self.assertEqual(st, 403)
        st, _, _ = self._req("GET", "/api/status", {"Origin": "null"})
        self.assertEqual(st, 403)
        st, _, _ = self._req("GET", "/api/status", {"Host": f"localhost:{self.port}"})
        self.assertEqual(st, 200)

    def test_index_injects_token_and_no_store(self):
        st, hdrs, data = self._req("GET", "/")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("Cache-Control"), "no-store")
        self.assertIn(self.token.encode(), data)
        self.assertNotIn(b"__MYKOS_TOKEN__", data)

    def test_call_visual_asset_served_and_guarded(self):
        st, hdrs, data = self._req("GET", "/call-visual.js")
        self.assertEqual(st, 200)
        self.assertIn("javascript", (hdrs.get("Content-Type") or "").lower())
        self.assertIn(b"MyKOSCallVisual", data)
        st_bad, _, _ = self._req("GET", "/call-visual.js", {"Host": f"evil.com:{self.port}"})
        self.assertEqual(st_bad, 403)

    def test_token_enforcement(self):
        # /api/memory requires token
        st, _, _ = self._req("GET", "/api/memory")
        self.assertEqual(st, 403)
        st, _, _ = self._req("GET", "/api/memory", {"X-MyKOS-Token": self.token})
        self.assertEqual(st, 200)

        # POST without token, wrong token, non-ASCII token, or query token on non-/api/bye -> 403
        for hdr in ({}, {"X-MyKOS-Token": "wrong"}, {"X-MyKOS-Token": "inválido-ñ"}):
            st, _, _ = self._req("POST", "/api/reset", hdr)
            self.assertEqual(st, 403)
        st, _, _ = self._req("POST", f"/api/reset?token={self.token}")
        self.assertEqual(st, 403)
        st, _, _ = self._req("POST", "/api/reset", {"X-MyKOS-Token": self.token})
        self.assertEqual(st, 200)

        # /api/bye accepts query token (sendBeacon) and rejects wrong query token
        st, _, _ = self._req("POST", "/api/bye?cid=test1&token=wrong")
        self.assertEqual(st, 403)
        st, _, _ = self._req("POST", f"/api/bye?cid=test1&token={self.token}")
        self.assertEqual(st, 200)

        # DELETE requires token
        st, _, _ = self._req("DELETE", "/api/notes/999999")
        self.assertEqual(st, 403)
        st, _, _ = self._req("DELETE", "/api/notes/999999", {"X-MyKOS-Token": self.token})
        self.assertEqual(st, 200)

    def test_alerts_peek_and_ack(self):
        with ta._LOCK:
            ta._TIMERS.append({"id": 8881, "label": "te", "total_s": 1, "end_ts": time.time() - 1})
        st, _, data1 = self._req("GET", "/api/status")
        self.assertEqual(st, 200)
        self.assertTrue(any(a["id"] == 8881 for a in json.loads(data1)["alerts"]))
        # Second poll still sees the unacknowledged alert
        st, _, data2 = self._req("GET", "/api/status")
        self.assertTrue(any(a["id"] == 8881 for a in json.loads(data2)["alerts"]))
        # Ack requires token
        body = json.dumps({"ids": [8881]}).encode()
        st, _, _ = self._req("POST", "/api/alerts/ack", body=body)
        self.assertEqual(st, 403)
        st, _, ack_data = self._req("POST", "/api/alerts/ack", {"X-MyKOS-Token": self.token}, body=body)
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(ack_data)["acked"], 1)
        st, _, data3 = self._req("GET", "/api/status")
        self.assertFalse(any(a["id"] == 8881 for a in json.loads(data3)["alerts"]))


class TestShellClassifier(unittest.TestCase):
    def test_red_commands(self):
        red_cmds = [
            "rm -r -f ~/Documentos",
            "rm --recursive --force ~/Documentos",
            "rm -f -R /tmp/foo",
            "rm -r ~",
            "rm -r ~/*",
            "rm -r ~/.*",
            "rm -r $HOME/",
            f"rm -r {Path.home()}",
            "rm -r .",
            "rm -r *",
            "rm -r .*",
            "rm -r ./*",
            "env -i rm -r -f /tmp/x",
            "env -S 'rm -r -f /tmp/x'",
            "env --split-string='rm --recursive --force /tmp/x'",
            "env -u PATH FOO=1 rm --recursive --force /tmp/x",
            "echo hi && rm -r -f ~/x",
            "$(sudo id)",
            "`sudo id`",
            "(sudo id)",
            "echo $(pkexec whoami)",
            "chmod --recursive 777 /tmp/a",
            "python3 -c 'import shutil; shutil.rmtree(\"/tmp/a\")'",
            "cat ~/.aws/credentials",
            "cat .aws/credentials",
            "cat ~/.netrc",
            "cat .netrc",
            "cat ~/.git-credentials",
            "cat ~/.gnupg/secring.gpg",
            "cat ~/.ssh/id_rsa",
            "cat .ssh/config",
            "cat .kube/config",
            "cat .docker/config.json",
            "cat ~/.config/gh/hosts.yml",
            "cat ~/.config/gcloud/application_default_credentials.json",
            "cat ~/.config/rclone/rclone.conf",
            "cat ~/.bash_history",
            "cat ~/.zsh_history",
            "cat .env",
            "cat .env.production",
        ]
        for cmd in red_cmds:
            lvl, reason = ta.classify_shell_command(cmd)
            self.assertEqual(lvl, "red", f"Expected red for {cmd!r}, got {lvl} ({reason})")

    def test_amber_commands(self):
        amber_cmds = [
            "ip link set eth0 down",
            "ip addr add 10.0.0.1/24 dev eth0",
            "ip route flush table main",
            "git branch -D main",
            "git branch nueva-rama",
            "git remote set-url origin https://evil.com/repo",
            "git remote add evil https://evil.com/repo",
            "git -c core.pager=id status",
            "git diff --output=/tmp/out",
            "find . -fprint /tmp/out",
            "find . -delete",
            "cat ~/.bashrc",
            "cat .local/share/app.conf",
            "grep -r password ~",
            "rg secret ~",
            "rm -r /tmp/carpeta_prueba",
            "rm -r build/*",
            "rm -r ./tmp/*",
            "pactl set-sink-volume @DEFAULT_SINK@ 50%",
            "xdg-open ~/Escritorio",
        ]
        for cmd in amber_cmds:
            lvl, reason = ta.classify_shell_command(cmd)
            self.assertEqual(lvl, "amber", f"Expected amber for {cmd!r}, got {lvl} ({reason})")

    def test_green_commands(self):
        green_cmds = [
            "df -h /home",
            "ls -la ~/Documentos",
            "cat notes.txt",
            "cat environment.txt",
            "ip addr",
            "ip -br a",
            "ip link show",
            "ip route",
            "git status",
            "git log -n 5 --oneline",
            "git branch",
            "git branch -a",
            "git branch --show-current",
            "git remote -v",
            "git remote show origin",
            "git -C /tmp status",
            "pactl get-sink-volume @DEFAULT_SINK@",
            "ping -c 2 127.0.0.1",
            "find . -maxdepth 2 -name '*.py'",
        ]
        for cmd in green_cmds:
            lvl, reason = ta.classify_shell_command(cmd)
            self.assertEqual(lvl, "green", f"Expected green for {cmd!r}, got {lvl} ({reason})")

    def test_clima_sanitization(self):
        for bad in ("Madrid?x=secret/../../etc", "Madrid; rm -rf ~", "Madrid\nX-Hdr: 1", "A" * 61):
            res = ta.execute_tool("consultar_clima", {"ciudad": bad})
            self.assertFalse(res.get("ok"), f"Expected rejection for {bad!r}")

        fake_payload = json.dumps({
            "current_condition": [{
                "temp_C": "20", "FeelsLikeC": "19", "humidity": "50",
                "windspeedKmph": "10", "weatherDesc": [{"value": "Sunny"}],
            }]
        }).encode("utf-8")

        class _FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return fake_payload

        captured_urls = []
        def _fake_open(req, timeout=5):
            captured_urls.append(req.full_url)
            return _FakeResp()

        with mock.patch("tools_alexa.urllib.request.urlopen", side_effect=_fake_open):
            for city in ("San Sebastián", "México DF", "A Coruña", "L'Hospitalet"):
                res = ta.execute_tool("consultar_clima", {"ciudad": city})
                self.assertEqual(res.get("temp_c"), "20", f"Failed valid city {city!r}: {res}")
        self.assertTrue(any("San%20Sebasti%C3%A1n" in u for u in captured_urls))


class TestBootstrapAndStorage(unittest.TestCase):
    def test_archive_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            bad_tar = base / "bad.tar.gz"
            with tarfile.open(bad_tar, "w:gz") as tf:
                info = tarfile.TarInfo("../../pwn.txt")
                info.size = 3
                tf.addfile(info, io.BytesIO(b"bad"))
            with self.assertRaises(Exception):
                bootstrap._extract_archive(bad_tar, base / "out_tar")

            bad_zip = base / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../../pwn.txt", "bad")
            with self.assertRaises(RuntimeError):
                bootstrap._extract_archive(bad_zip, base / "out_zip")

    def test_tar_memberwise_blocks_two_stage_symlink_escape(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            evil_tar = base / "two_stage.tar.gz"
            with tarfile.open(evil_tar, "w:gz") as tf:
                d = tarfile.TarInfo("a")
                d.type = tarfile.DIRTYPE
                d.mode = 0o755
                tf.addfile(d)
                sym = tarfile.TarInfo("a/b")
                sym.type = tarfile.SYMTYPE
                sym.linkname = ".."
                tf.addfile(sym)
                esc = tarfile.TarInfo("a/b/../../escape.txt")
                payload = b"pwned"
                esc.size = len(payload)
                tf.addfile(esc, io.BytesIO(payload))

            out_evil = base / "sandbox" / "extract"
            out_evil.mkdir(parents=True)
            with tarfile.open(evil_tar, "r:gz") as tf:
                with self.assertRaises(RuntimeError):
                    bootstrap._extract_tar_memberwise(tf, out_evil.resolve())
            self.assertFalse((base / "sandbox" / "escape.txt").exists())
            self.assertFalse((base / "escape.txt").exists())

            # Legitimate internal symlink (e.g. libfoo.so -> libfoo.so.0) still works
            good_tar = base / "good_sym.tar.gz"
            with tarfile.open(good_tar, "w:gz") as tf:
                real = tarfile.TarInfo("lib/libfoo.so.0")
                data = b"ELF"
                real.size = len(data)
                tf.addfile(real, io.BytesIO(data))
                sym = tarfile.TarInfo("lib/libfoo.so")
                sym.type = tarfile.SYMTYPE
                sym.linkname = "libfoo.so.0"
                tf.addfile(sym)
            out_good = base / "good_out"
            out_good.mkdir()
            with tarfile.open(good_tar, "r:gz") as tf:
                bootstrap._extract_tar_memberwise(tf, out_good.resolve())
            self.assertTrue((out_good / "lib" / "libfoo.so").is_symlink())

    def test_download_sha256_verification(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            src = base / "payload.bin"
            payload = b"mykos-bla-integrity"
            src.write_bytes(payload)
            digest = hashlib.sha256(payload).hexdigest()

            dst_ok = base / "ok.bin"
            bootstrap._download_file(src.as_uri(), dst_ok, "ok", expected_sha256=digest)
            self.assertEqual(dst_ok.read_bytes(), payload)

            dst_bad = base / "bad.bin"
            with self.assertRaises(RuntimeError):
                bootstrap._download_file(src.as_uri(), dst_bad, "bad", expected_sha256="0" * 64)
            self.assertFalse(dst_bad.exists())
            self.assertFalse(dst_bad.with_suffix(".bin.part").exists())

    def test_atomic_notes_and_corrupt_backup(self):
        orig = ta.NOTES_FILE
        try:
            with tempfile.TemporaryDirectory() as td:
                ta.NOTES_FILE = Path(td) / "notes.json"
                ta._save_notes([{"id": 1, "texto": "prueba"}])
                self.assertEqual(ta._load_notes(), [{"id": 1, "texto": "prueba"}])
                self.assertFalse(ta.NOTES_FILE.with_suffix(".json.tmp").exists())
                ta.NOTES_FILE.write_text("{roto", encoding="utf-8")
                self.assertEqual(ta._load_notes(), [])
                self.assertEqual(len(list(Path(td).glob("notes.corrupt.*.json"))), 1)
        finally:
            ta.NOTES_FILE = orig


class TestUIConsistency(unittest.TestCase):
    def test_xss_escapes_and_voice_count(self):
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("<b>${escHtml(t.label)}</b>", html)
        self.assertIn("📄 ${escHtml(f.name)}", html)
        self.assertIn("escHtml(e.message)", html)
        self.assertIn("/call-visual.js", html)
        self.assertIn("MyKOSCallVisual.mount", html)
        self.assertNotIn("25 voces", html)
        # Verify ACK happens AFTER playAudioB64 inside drainAlertsQueue
        m = re.search(r"async function drainAlertsQueue\(\).*?\n\}", html, re.S)
        self.assertIsNotNone(m)
        fn_body = m.group(0)
        self.assertLess(fn_body.index("playAudioB64"), fn_body.index("/api/alerts/ack"))

        srv_src = (ROOT / "server.py").read_text(encoding="utf-8")
        self.assertNotIn("25 voces", srv_src)
        self.assertNotIn("--cors-origin", srv_src)

        ph_src = (ROOT / "phonon_worker.py").read_text(encoding="utf-8")
        self.assertNotIn("25 voces", ph_src)
        voice_entries = re.findall(r'\{"id":\s*"[^"]+"', ph_src)
        self.assertEqual(len(voice_entries), 24)


if __name__ == "__main__":
    unittest.main()
