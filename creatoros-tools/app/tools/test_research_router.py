"""Unit tests for Phase 3 Research Automation FastAPI endpoints."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.db.database import init_db
from tool_server import app


class TestResearchRouter(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._old_db = os.environ.get("CREATOROS_DB_PATH")
        os.environ["CREATOROS_DB_PATH"] = str(Path(self._tmpdir.name) / "test_creatoros.db")
        init_db()
        self.client = TestClient(app)

    def tearDown(self):
        if self._old_db is None:
            os.environ.pop("CREATOROS_DB_PATH", None)
        else:
            os.environ["CREATOROS_DB_PATH"] = self._old_db
        self._tmpdir.cleanup()

    @patch("app.tools.research_router.extract_article")
    def test_extract_article_success(self, mock_extract):
        mock_extract.return_value = {
            "sourceName": "VnExpress",
            "sourceUrl": "https://vnexpress.net/test-1.html",
            "title": "Bai bao test AI",
            "description": "Mo ta ngan",
            "content": "Noi dung bai bao " * 40,
            "author": ["Nguyen Van A"],
            "publishedAt": "2026-12-01T08:00:00+07:00",
            "thumbnail": "https://example.com/thumb.jpg",
            "images": [{"url": "https://example.com/thumb.jpg"}],
            "extraction": {"status": "SUCCESS", "contentLength": 680},
        }

        resp = self.client.post(
            "/tools/extract",
            json={
                "url": "https://vnexpress.net/test-1.html",
                "source_name": "VnExpress",
                "max_content_chars": 300,
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "success")
        self.assertEqual(body["data"]["title"], "Bai bao test AI")
        self.assertLessEqual(len(body["data"]["content"]), 300)

    def test_dedup_and_save_selected_flow(self):
        articles = [
            {
                "source_name": "VnExpress",
                "source_url": "https://vnexpress.net/ai-news-1.html",
                "title": "Viet Nam ung dung AI trong giao duc dai hoc",
                "description": "Mo ta 1",
                "content": "Noi dung 1",
            },
            {
                "source_name": "Tuoi Tre",
                "source_url": "https://vnexpress.net/ai-news-1.html",  # duplicate URL
                "title": "Tin khac nhung trung URL",
                "description": "Mo ta 2",
                "content": "Noi dung 2",
            },
            {
                "source_name": "Dan Tri",
                "source_url": "https://dantri.com.vn/ai-news-2.htm",
                "title": "Viet Nam ung dung AI trong giao duc dai hoc 2026",  # similar title
                "description": "Mo ta 3",
                "content": "Noi dung 3",
            },
            {
                "source_name": "Thanh Nien",
                "source_url": "https://thanhnien.vn/chip-ban-dan-123.htm",
                "title": "Phat trien cong nghiep ban dan tai khu cong nghe cao",
                "description": "Mo ta 4",
                "content": "Noi dung 4",
            },
        ]

        dedup_resp = self.client.post(
            "/tools/dedup",
            json={"run_id": "run-test-001", "articles": articles},
        )
        self.assertEqual(dedup_resp.status_code, 200)
        dedup_data = dedup_resp.json()["data"]
        self.assertEqual(dedup_data["total_received"], 4)
        self.assertEqual(dedup_data["unique_count"], 2)
        self.assertEqual(dedup_data["duplicates_removed"], 2)

        raw_resp = self.client.get("/tools/db/raw?run_id=run-test-001")
        self.assertEqual(raw_resp.status_code, 200)
        self.assertEqual(raw_resp.json()["data"]["count"], 2)

        sel_resp = self.client.post(
            "/tools/db/selected",
            json={
                "run_id": "run-test-001",
                "topic": "AI & Cong nghe",
                "selected_articles": [
                    {
                        "source_name": "VnExpress",
                        "source_url": "https://vnexpress.net/ai-news-1.html",
                        "title": "Viet Nam ung dung AI trong giao duc dai hoc",
                        "verified_summary": "Tom tat da xac minh.",
                        "reliability_score": 0.9,
                        "selection_reason": "Nguon chinh thong",
                    }
                ],
            },
        )
        self.assertEqual(sel_resp.status_code, 200)
        self.assertEqual(sel_resp.json()["data"]["saved_count"], 1)


if __name__ == "__main__":
    unittest.main()
