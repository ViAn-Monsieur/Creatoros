"""Unit tests for Phase 6 Human Approval & Social Publishing endpoints."""

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.db.database import init_db
from tool_server import app


class TestPublishRouter(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._old_db = os.environ.get("CREATOROS_DB_PATH")
        os.environ["CREATOROS_DB_PATH"] = str(Path(self._tmpdir.name) / "test_pub.db")
        init_db()
        self.client = TestClient(app)

    def tearDown(self):
        if self._old_db is None:
            os.environ.pop("CREATOROS_DB_PATH", None)
        else:
            os.environ["CREATOROS_DB_PATH"] = self._old_db
        self._tmpdir.cleanup()

    def test_approval_guard_and_duplicate_publish_guard(self):
        save = self.client.post(
            "/tools/db/contents",
            json={
                "contents": [
                    {
                        "run_id": "run-pub-test",
                        "title": "Bai test xuat ban",
                        "article_post": "Noi dung bai viet test " * 15,
                        "summary": "Tom tat test.",
                        "hashtags": "#CreatorOS",
                        "citations": ["https://example.com"],
                    }
                ]
            },
        )
        cid = save.json()["data"]["content_ids"][0]

        # 1. Cannot publish while PENDING_REVIEW
        blocked = self.client.post("/tools/publish/export", json={"content_id": cid, "platform": "social_package"})
        self.assertEqual(blocked.json()["status"], "error")
        self.assertIn("Human approval required", blocked.json()["error"])

        # 2. Approve content
        rev = self.client.post(
            f"/tools/db/contents/{cid}/review",
            json={"approval_status": "APPROVED", "reviewer_note": "OK to publish"},
        )
        self.assertEqual(rev.json()["status"], "success")

        # 3. Publish succeeds
        pub1 = self.client.post("/tools/publish/export", json={"content_id": cid, "platform": "social_package"})
        self.assertEqual(pub1.json()["status"], "success")
        pkg_path = Path(pub1.json()["data"]["package_path"])
        self.assertTrue(pkg_path.exists())

        # 4. Duplicate publish is blocked with warning
        pub2 = self.client.post("/tools/publish/export", json={"content_id": cid, "platform": "social_package"})
        self.assertEqual(pub2.json()["status"], "partial")
        self.assertTrue(pub2.json()["data"]["already_published"])

        pkg_path.unlink(missing_ok=True)
        cap_path = Path(pub1.json()["data"]["caption_path"])
        cap_path.unlink(missing_ok=True)

    @patch("app.tools.publish_router.requests.post")
    def test_telegram_discord_and_facebook_channels(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"ok": True, "result": {"message_id": 999}}
        mock_post.return_value = mock_resp

        save = self.client.post(
            "/tools/db/contents",
            json={
                "contents": [
                    {
                        "run_id": "run-multi-pub",
                        "title": "Tin test da kenh",
                        "article_post": "Noi dung bai viet test da kenh " * 12,
                        "summary": "Tom tat ngan.",
                        "hashtags": "#AI #CreatorOS",
                        "citations": ["https://example.com"],
                    }
                ]
            },
        )
        cid = save.json()["data"]["content_ids"][0]
        self.client.post(f"/tools/db/contents/{cid}/review", json={"approval_status": "APPROVED"})

        # Facebook package
        fb = self.client.post("/tools/publish/export", json={"content_id": cid, "platform": "facebook"})
        self.assertEqual(fb.json()["status"], "success")
        Path(fb.json()["data"]["package_path"]).unlink(missing_ok=True)
        Path(fb.json()["data"]["caption_path"]).unlink(missing_ok=True)

        # Telegram
        tg = self.client.post(
            "/tools/publish/telegram",
            json={"content_id": cid, "bot_token": "fake-token", "chat_id": "@test"},
        )
        self.assertEqual(tg.json()["status"], "success")
        self.assertEqual(tg.json()["data"]["message_id"], "999")

        # Discord
        dc = self.client.post(
            "/tools/publish/discord",
            json={"content_id": cid, "webhook_url": "https://discord.com/api/webhooks/fake"},
        )
        self.assertEqual(dc.json()["status"], "success")

        # Direct publish-log endpoint (used by n8n native Telegram node)
        rec = self.client.post(
            "/tools/db/publish-log",
            json={
                "content_id": cid,
                "platform": "telegram_native",
                "status": "SUCCESS",
                "external_id": "12345",
                "published_url": "telegram://chat/@demo",
            },
        )
        self.assertEqual(rec.json()["status"], "success")
        self.assertGreater(rec.json()["data"]["log_id"], 0)


if __name__ == "__main__":
    unittest.main()
