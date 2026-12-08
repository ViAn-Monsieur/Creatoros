"""Unit tests for Phase 7 QA & Security Tools (SSRF, Citation Verify, Media Inspect)."""

import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.security import validate_public_http_url
from app.db.database import init_db
from tool_server import app


class TestQARouter(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._old_db = os.environ.get("CREATOROS_DB_PATH")
        os.environ["CREATOROS_DB_PATH"] = str(Path(self._tmpdir.name) / "test_qa.db")
        init_db()
        self.client = TestClient(app)

    def tearDown(self):
        if self._old_db is None:
            os.environ.pop("CREATOROS_DB_PATH", None)
        else:
            os.environ["CREATOROS_DB_PATH"] = self._old_db
        self._tmpdir.cleanup()

    def test_ssrf_blocks_localhost_and_private_ips(self):
        ok1, _ = validate_public_http_url("http://127.0.0.1:8001/health")
        ok2, _ = validate_public_http_url("http://192.168.1.1/admin")
        ok3, _ = validate_public_http_url("file:///etc/passwd")
        self.assertFalse(ok1)
        self.assertFalse(ok2)
        self.assertFalse(ok3)

        resp = self.client.post("/tools/extract", json={"url": "http://127.0.0.1:8001/health"})
        self.assertEqual(resp.json()["status"], "error")
        self.assertIn("Blocked", resp.json()["error"])

    def test_verify_content_passes_and_catches_missing_citations(self):
        bad = self.client.post(
            "/tools/qa/verify-content",
            json={"article_post": "short", "summary": "s", "video_script": [], "citations": []},
        ).json()
        self.assertFalse(bad["data"]["passed"])
        self.assertGreater(len(bad["data"]["issues"]), 0)

        good = self.client.post(
            "/tools/qa/verify-content",
            json={
                "article_post": "Noi dung bai viet day du " * 15,
                "summary": "Tom tat day du thong tin bai bao cong nghe.",
                "video_script": [{"scene_no": 1}, {"scene_no": 2}],
                "citations": ["https://vnexpress.net/test-1.html"],
            },
        ).json()
        self.assertTrue(good["data"]["passed"])
        self.assertEqual(good["data"]["quality_score"], 1.0)


if __name__ == "__main__":
    unittest.main()
