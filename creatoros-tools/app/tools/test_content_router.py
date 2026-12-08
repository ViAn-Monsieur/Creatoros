"""Unit tests for Phase 4 Content Production database endpoints."""

import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.db.database import init_db
from tool_server import app


class TestContentRouter(unittest.TestCase):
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

    def test_selected_to_contents_flow(self):
        # Seed raw + selected article
        self.client.post(
            "/tools/dedup",
            json={
                "run_id": "run-p4-001",
                "articles": [
                    {
                        "source_name": "VnExpress",
                        "source_url": "https://vnexpress.net/p4-test.html",
                        "title": "AI trong y te 2026",
                        "description": "Mo ta ngan",
                        "content": "Noi dung chi tiet",
                        "images": ["https://example.com/a.jpg"],
                    }
                ],
            },
        )
        sel_resp = self.client.post(
            "/tools/db/selected",
            json={
                "run_id": "run-p4-001",
                "topic": "AI",
                "selected_articles": [
                    {
                        "source_name": "VnExpress",
                        "source_url": "https://vnexpress.net/p4-test.html",
                        "title": "AI trong y te 2026",
                        "verified_summary": "Tom tat xac minh AI y te.",
                        "reliability_score": 0.92,
                        "selection_reason": "Nguon chinh thong",
                    }
                ],
            },
        )
        sel_id = sel_resp.json()["data"]["selected_ids"][0]

        # 1. Fetch selected joined with raw images/title
        fetched = self.client.get("/tools/db/selected?only_pending=true").json()
        self.assertEqual(fetched["data"]["count"], 1)
        self.assertEqual(fetched["data"]["selected_articles"][0]["images"], ["https://example.com/a.jpg"])

        # 2. Save generated content
        save_resp = self.client.post(
            "/tools/db/contents",
            json={
                "contents": [
                    {
                        "run_id": "run-p4-001",
                        "selected_article_id": sel_id,
                        "title": "AI trong y te 2026",
                        "article_post": "Bai viet chi tiet " * 20,
                        "summary": "Tom tat ngan.",
                        "video_script_json": [
                            {"scene_no": 1, "duration_sec": 10, "narration": "Mo dau", "visual_suggestion": "Anh 1"}
                        ],
                        "podcast_segment": "Xin chao cac ban...",
                        "hashtags": "#AI #YTe",
                        "citations": ["https://vnexpress.net/p4-test.html"],
                        "quality_check": "PASS",
                    }
                ]
            },
        )
        self.assertEqual(save_resp.status_code, 200)
        self.assertEqual(save_resp.json()["data"]["saved_count"], 1)

        # 3. Verify only_pending=true now returns 0
        pending = self.client.get("/tools/db/selected?only_pending=true").json()
        self.assertEqual(pending["data"]["count"], 0)

        # 4. List contents
        listed = self.client.get("/tools/db/contents").json()
        self.assertEqual(listed["data"]["count"], 1)
        self.assertEqual(listed["data"]["contents"][0]["approval_status"], "PENDING_REVIEW")


if __name__ == "__main__":
    unittest.main()
