"""Exercise queue hot paths without timing thresholds or external dependencies."""
import gzip
import http.client
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import jlc_workbench_bridge as wb


def event(frame):
    return json.loads(frame.split(b"data: ", 1)[1])


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "queue.json"
        self.store = wb._QueueStore(self.path)
        self.addCleanup(self.store.close_all)

    def test_cache_sharing_and_lazy_gzip(self):
        self.store.add("建议" * 200)
        with patch.object(wb.gzip, "compress", wraps=gzip.compress) as encode:
            first, a = self.store.subscribe()
            second, b = self.store.subscribe()
            self.assertIs(a, b)
            self.assertEqual(encode.call_count, 0)
            rev, raw, gz, hit = self.store.snapshot_payload()
            self.assertTrue(hit)
            self.assertEqual(gzip.decompress(gz), raw)
            self.assertEqual(event(a), json.loads(raw))
            self.store.snapshot_payload()
            self.assertEqual(encode.call_count, 1)
            self.store.resolve("SUG-1", "applied", "完成")
            self.assertEqual(first.get_nowait(), second.get_nowait())
            self.assertEqual(self.store.current_revision(), rev + 1)
            self.assertEqual(self.store.snapshot_payload(compress=False)[2], b"")
            self.assertEqual(encode.call_count, 1)
            self.assertNotEqual(a, self.store.subscribe()[1])

    def test_slow_client_receives_one_current_snapshot(self):
        slow, _ = self.store.subscribe()
        fast, _ = self.store.subscribe()
        for i in range(slow.maxsize + 1):
            rev, _ = self.store.add(str(i))
            self.assertEqual(event(fast.get_nowait())["prev_rev"], rev - 1)
        self.assertEqual(slow.qsize(), 1)
        full = event(slow.get_nowait())
        self.assertEqual(full["rev"], rev)
        self.assertEqual(full["suggestions"], wb._load_queue(self.path))
        self.store.resolve("SUG-1", "rejected", "原因")
        self.assertEqual(event(slow.get_nowait())["prev_rev"], rev)

    def test_external_edit_invalidation_and_resubscribe(self):
        self.store.add("A")
        old, _ = self.store.subscribe()
        self.store.unsubscribe(old)
        stream, _ = self.store.subscribe()
        wb.add_suggestion(self.path, "B")
        # A new connection can detect an edit before the watcher. Both consumers must see it.
        _, frame = self.store.subscribe()
        self.assertEqual(event(frame)["count"], 2)
        self.assertEqual(event(stream.get(timeout=2))["op"], "add")
        wb.resolve_suggestion(self.path, "SUG-1", "applied", "已修改")
        delta = event(stream.get(timeout=3))
        self.assertEqual(delta["op"], "resolve")
        self.assertEqual(delta["suggestion"]["reply"], "已修改")
        self.store.add("C")
        self.assertEqual(wb._load_queue(self.path)[0]["reply"], "已修改")
        stream.get_nowait()
        wb._save_queue(self.path, wb._load_queue(self.path)[1:])
        self.store.subscribe()
        self.assertEqual(event(stream.get(timeout=2))["count"], 2)

    def test_failed_write_cannot_publish_or_pollute_next_change(self):
        self.store.add("A")
        stream, _ = self.store.subscribe()
        original = self.path.read_bytes()
        with patch.object(wb.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.store.resolve("SUG-1", "applied", "not persisted")
            with self.assertRaises(OSError):
                self.store.add("lost")
        self.assertEqual(self.store.current_revision(), 1)
        self.assertTrue(stream.empty())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.tmp")))
        with patch.object(wb, "_encode_row", wraps=wb._encode_row) as encode:
            self.store.add("B")
            self.assertEqual(encode.call_count, 1)
        self.assertEqual([i["text"] for i in wb._load_queue(self.path)], ["A", "B"])
        self.assertEqual(wb._load_queue(self.path)[0]["status"], "pending")

    def test_conditional_get_does_not_serialize_queue(self):
        self.store.add("C" * 1024)
        handler = wb.make_bridge_handler(self.path, "http://127.0.0.1")
        server = wb.FastBridgeServer(("127.0.0.1", 0), handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client = http.client.HTTPConnection(*server.server_address, timeout=5)
        self.addCleanup(client.close)
        with patch.object(handler._queue_store, "snapshot_payload", wraps=handler._queue_store.snapshot_payload) as snap:
            client.request("GET", "/api/suggestions", headers={"If-None-Match": '"rev-1"'})
            response = client.getresponse()
            self.assertEqual(response.status, 304)
            response.read()
            client.request("GET", "/api/suggestions?since_rev=1")
            self.assertTrue(json.loads(client.getresponse().read())["unchanged"])
            snap.assert_not_called()
            client.request("GET", "/api/suggestions?since_rev=0")
            self.assertEqual(json.loads(client.getresponse().read())["count"], 1)
            snap.assert_called_once()

    def test_delete_and_clear_preserve_remaining_rows_priorities_and_stream(self):
        for label, priority in [("A", "urgent"), ("B", "high"), ("C", "normal")]:
            self.store.add(label, priority=priority)
        stream, initial = self.store.subscribe()
        self.assertEqual(event(initial)["count"], 3)
        with patch.object(wb.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.store.delete("SUG-3")
            with self.assertRaises(OSError):
                self.store.clear("all")
        self.assertTrue(stream.empty())
        self.assertIs(initial, self.store.subscribe()[1])
        self.store.delete("sug-2")
        deleted = event(stream.get_nowait())
        self.assertEqual((deleted["op"], deleted["id"], deleted["prev_rev"]), ("delete", "SUG-2", 3))
        self.store.resolve("SUG-3", "applied", "done")
        self.assertEqual(event(stream.get_nowait())["suggestion"]["text"], "C")
        self.assertEqual(self.store.clear(), (6, 1))
        retained = event(stream.get_nowait())
        self.assertEqual(retained["suggestions"][0]["priority"], "urgent")
        self.assertEqual(retained["suggestions"], wb._load_queue(self.path))
        self.store.add("D")
        self.assertEqual([row["text"] for row in wb._load_queue(self.path)], ["A", "D"])
        self.assertEqual(self.store.clear("all"), (8, 2))
        self.assertEqual(event(self.store.subscribe()[1])["count"], 0)

    @unittest.skipUnless(shutil.which("node"), "Node is needed to exercise the iframe")
    def test_iframe_queue(self):
        script = wb.build_iframe_html().split("<script>", 1)[1].split("</script>", 1)[0]
        proc = subprocess.run(["node", str(Path(__file__).with_name("workbench_queue.cjs"))],
                              input=script, text=True, encoding="utf8", capture_output=True, timeout=15)
        self.assertEqual(proc.returncode, 0, proc.stderr[-1500:])
        self.assertIn("workbench queue OK", proc.stdout)
