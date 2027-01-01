import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.request import urlopen
from http.server import ThreadingHTTPServer
from docdrift.index import KnowledgeIndex, split_markdown, CHUNK_WORDS
from docdrift.benchmark import evaluate
from docdrift.web import handler_for


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "docs"
        self.root.mkdir()
        self.database = Path(self.temp.name) / "index.sqlite"
        self.index = KnowledgeIndex(self.database)

    def tearDown(self):
        self.index.close()
        self.temp.cleanup()

    def write(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def test_incremental_sync_replaces_stale_chunks(self):
        self.write("policy.md", "# Travel\n## Approval\nold reimbursement\n## Hotel\nold hotel")
        first = self.index.sync(self.root)
        self.assertEqual((first.added, first.chunks), (1, 2))
        second = self.index.sync(self.root)
        self.assertEqual((second.unchanged, second.modified), (1, 0))
        self.write("policy.md", "# Travel\n## Approval\nnew allowance")
        changed = self.index.sync(self.root)
        self.assertEqual((changed.modified, changed.chunks), (1, 1))
        self.assertEqual(self.index.search("reimbursement"), [])
        self.assertEqual(self.index.search("allowance")[0].heading, "Travel > Approval")

    def test_deletion_removes_index_entries(self):
        self.write("vpn.md", "# VPN\ncertificate timeout")
        self.index.sync(self.root)
        (self.root / "vpn.md").unlink()
        result = self.index.sync(self.root)
        self.assertEqual((result.removed, result.chunks), (1, 0))
        self.assertEqual(self.index.search("certificate"), [])

    def test_heading_ranking_and_provenance(self):
        self.write("a.md", "# Network\nDNS resolver")
        self.write("b.md", "# DNS\nresolver")
        self.index.sync(self.root)
        hits = self.index.search("DNS")
        self.assertEqual(hits[0].path, "b.md")
        self.assertEqual(hits[0].ordinal, 1)

    def test_query_special_characters_are_safe(self):
        self.write("a.md", "# Security\nquote and UNION")
        self.index.sync(self.root)
        self.assertEqual(self.index.search('"'), [])
        self.assertEqual(self.index.search("UNION OR *"), self.index.search("UNION OR"))
        self.assertEqual(self.index.stats()["documents"], 1)

    def test_bad_document_does_not_destroy_index(self):
        self.write("a.md", "previous version")
        self.index.sync(self.root)
        (self.root / "a.md").write_bytes(b"\xff\xfe")
        with self.assertRaises(UnicodeDecodeError):
            self.index.sync(self.root)
        self.assertEqual(len(self.index.search("previous")), 1)

    def test_wrong_root_cannot_wipe_index(self):
        self.write("a.md", "test entry")
        self.index.sync(self.root)
        with self.assertRaises(ValueError):
            self.index.sync(self.root.parent)
        self.assertEqual(len(self.index.search("entry")), 1)

    def test_split_chunks_bounded_and_overlap(self):
        words = [f"word{i}" for i in range(500)]
        chunks = list(split_markdown("# Topic\n" + " ".join(words), "doc"))
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c.body.split()) <= CHUNK_WORDS for c in chunks))
        self.assertIn(chunks[1].body.split()[0], chunks[0].body.split())

    def test_fenced_code_not_treated_as_header(self):
        chunks = list(split_markdown("# Real\n~~~\n# fake\n~~~\n## Next\ntext", "doc"))
        self.assertEqual(chunks[0].heading, "Real")
        self.assertIn("# fake", chunks[0].body)
        self.assertEqual(chunks[1].heading, "Real > Next")

    def test_benchmark_and_local_http(self):
        self.write("vpn.md", "# VPN\ncertificate expiry")
        self.index.sync(self.root)
        casefile = self.root.parent / "cases.json"
        casefile.write_text(json.dumps([{"query": "VPN", "expected_docs": ["vpn.md"]}]))
        report = evaluate(self.index, casefile)
        self.assertEqual(report["hit_rate"], 1)
        self.assertEqual(report["mean_reciprocal_rank"], 1)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler_for(self.database)) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/search?q=VPN") as response:
                    self.assertEqual(json.load(response)[0]["path"], "vpn.md")
                with urlopen(f"http://127.0.0.1:{server.server_port}/?q=%3Cscript%3E") as response:
                    html = response.read().decode()
                    self.assertIn("&lt;script&gt;", html)
                    self.assertNotIn('<script>', html)
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
