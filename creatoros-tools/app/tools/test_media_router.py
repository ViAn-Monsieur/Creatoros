"""Unit tests for Phase 5 Media Production endpoints (FFmpeg, Pillow, SQLite)."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from app.db.database import init_db
from app.tools.media_router import _clean_podcast_segment, _format_srt_timestamp
from tool_server import app


class TestMediaRouter(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._old_db = os.environ.get("CREATOROS_DB_PATH")
        os.environ["CREATOROS_DB_PATH"] = str(Path(self._tmpdir.name) / "test_media.db")
        init_db()
        self.client = TestClient(app)

    def tearDown(self):
        if self._old_db is None:
            os.environ.pop("CREATOROS_DB_PATH", None)
        else:
            os.environ["CREATOROS_DB_PATH"] = self._old_db
        self._tmpdir.cleanup()

    def test_format_srt_timestamp(self):
        self.assertEqual(_format_srt_timestamp(0.0), "00:00:00,000")
        self.assertEqual(_format_srt_timestamp(65.432), "00:01:05,432")

    def test_clean_podcast_segment_removes_repeated_greetings(self):
        raw = "Xin chào các bạn! Hôm nay có tin AI mới rất quan trọng https://ex.com #AI. Cảm ơn các bạn đã lắng nghe!"
        cleaned = _clean_podcast_segment(raw)
        self.assertNotIn("Xin chào", cleaned)
        self.assertNotIn("Cảm ơn", cleaned)
        self.assertNotIn("https://", cleaned)
        self.assertIn("tin AI mới", cleaned)

    def test_render_video_with_ffmpeg_and_fallback_card(self):
        # Seed a content row
        save = self.client.post(
            "/tools/db/contents",
            json={
                "contents": [
                    {
                        "run_id": "run-media-test",
                        "title": "Test Video CreatorOS",
                        "article_post": "Noi dung bai viet test " * 15,
                        "video_script_json": [
                            {"scene_no": 1, "duration_sec": 3, "narration": "Xin chao cac ban", "visual_suggestion": "Tech"}
                        ],
                        "podcast_segment": "Xin chao cac ban den voi ban tin.",
                        "citations": ["https://example.com"],
                    }
                ]
            },
        )
        content_id = save.json()["data"]["content_ids"][0]

        # Generate a 2-second silent MP3 via ffmpeg
        audio_path = Path(self._tmpdir.name) / "test_audio.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "2", str(audio_path)],
            capture_output=True,
            check=True,
        )

        # Create a small SRT file
        srt_path = Path(self._tmpdir.name) / "test.srt"
        srt_path.write_text("1\n00:00:00,000 --> 00:00:02,000\nXin chao CreatorOS\n", encoding="utf-8")

        resp = self.client.post(
            "/tools/media/video",
            json={
                "run_id": "run-media-test",
                "content_id": content_id,
                "title": "Test Video CreatorOS",
                "audio_path": str(audio_path),
                "srt_path": str(srt_path),
                "image_urls": [],
            },
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(body["status"], "success")
        video_path = Path(body["data"]["video_path"])
        self.assertTrue(video_path.exists())
        self.assertGreater(body["data"]["file_size_bytes"], 0)
        self.assertGreaterEqual(body["data"]["duration_sec"], 1.8)
        self.assertIn("video", body["data"]["streams"])
        self.assertIn("audio", body["data"]["streams"])

        # Clean up generated test video & card in data/media
        video_path.unlink(missing_ok=True)
        card_path = video_path.parents[1] / "images" / f"content_{content_id}_card.jpg"
        card_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
