import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.db.database import get_connection, init_db
from app.tools.philosophy_project_files import _project_lock
from tool_server import app


class TestPhilosophyProjectDeletion(unittest.TestCase):
    def setUp(self):
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = workspace / "data" / "media" / "philosophy"
        self.enterContext(patch("app.tools.philosophy_project_files.PHIL_ROOT", self.root))
        self.enterContext(patch.dict(os.environ, {"CREATOROS_DB_PATH": str(workspace / "test.db")}))
        init_db()
        self.client = TestClient(app)
        self.endpoint = "/tools/philosophy/projects/1"
        with get_connection() as conn:
            conn.execute("INSERT INTO workflow_runs(run_id, workflow_name) VALUES ('shared-run', 'Fixture')")
            conn.execute("INSERT INTO contents(id, run_id, title) VALUES (1, 'shared-run', 'First')")
            conn.execute("INSERT INTO contents(id, run_id, title) VALUES (2, 'shared-run', 'Second')")
            conn.execute("INSERT INTO publish_logs(content_id, platform, status) VALUES (1, 'social_package', 'SUCCESS')")
            conn.execute(
                "INSERT INTO philosophy_projects(id, run_id, title_vi, published_content_id) "
                "VALUES (1, 'shared-run', 'First', 1), (10, 'shared-run', 'Second', 2)"
            )

    def make_asset(self, relative_path):
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
        return path

    def test_delete_project_and_only_its_generated_assets(self):
        removed = [
            self.make_asset(name) for name in (
                "audio/proj_1_voice.mp3", "images/proj_1_scene_02_r12.jpg", "storyboards/proj_1_storyboard.json",
                "subtitles/proj_1.ass", "video/proj_1_seg_01.mp4", "video/philosophy_proj_1.mp4",
            )
        ]
        shared = self.make_asset("images/proj_1_scene_01.jpg")
        other_media = self.make_asset("audio/proj_1_legacy.wav")
        exported = self.make_asset("images/proj_1_exported.jpg")
        protected = [
            self.make_asset("video/philosophy_proj_10.mp4"), self.make_asset("audio/proj_10_voice.mp3"),
            self.make_asset("video/proj_1_notes.pdf"), self.make_asset("../bgm/proj_1_music.mp3"),
            self.make_asset("audio/proj_1_poll_01.mp3"), shared, other_media, exported,
        ]
        export = self.root.parents[1] / "published" / "social_package" / "content_2_social_package.json"
        export.parent.mkdir(parents=True)
        export.write_text(json.dumps({"content_id": 2, "media": {"image": str(exported)}}), encoding="utf-8")
        with get_connection() as conn:
            conn.execute("UPDATE philosophy_projects SET voice_path = ? WHERE id = 1", (str(protected[3]),))
            conn.execute(
                "UPDATE philosophy_projects SET storyboard_json = ? WHERE id = 10",
                (json.dumps({"scenes": [{"file_path": str(shared)}]}),),
            )
            conn.executemany(
                "INSERT INTO media_assets(id, run_id, content_id, asset_type, file_path) "
                "VALUES (?, 'shared-run', ?, ?, ?)",
                [(1, 1, "video", str(removed[-1])), (2, 2, "audio", str(other_media)), (3, 1, "image", str(shared))],
            )
        response = self.client.delete(self.endpoint)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "success")
        self.assertEqual(response.json()["data"]["deleted_files"], len(removed))
        self.assertEqual(response.json()["data"]["retained_shared_files"], 3)
        self.assertTrue(all(not path.exists() for path in removed))
        self.assertTrue(all(path.is_file() for path in [*protected, export]))
        with get_connection() as conn:
            self.assertEqual([r["id"] for r in conn.execute("SELECT id FROM philosophy_projects")], [10])
            self.assertEqual([r["id"] for r in conn.execute("SELECT id FROM media_assets")], [2])
            self.assertEqual(conn.execute("SELECT count(*) FROM contents").fetchone()[0], 2)
            self.assertEqual(conn.execute("SELECT count(*) FROM publish_logs").fetchone()[0], 1)
            self.assertEqual(conn.execute("SELECT count(*) FROM workflow_runs").fetchone()[0], 1)

    def test_failure_before_commit_restores_project_and_files(self):
        asset = self.make_asset("audio/proj_1_voice.mp3")
        with get_connection() as conn:
            conn.execute(
                "CREATE TRIGGER fail_delete BEFORE DELETE ON philosophy_projects "
                "BEGIN SELECT RAISE(ABORT, 'fixture failure'); END;"
            )
        with self.assertLogs("creatoros.philosophy_media", level="ERROR"):
            self.assertEqual(self.client.delete(self.endpoint).json()["status"], "error")
        self.assertEqual(asset.read_bytes(), b"fixture")
        self.assertEqual(self.client.get(self.endpoint).json()["status"], "success")

    def test_active_generation_blocks_delete_and_cleanup_can_be_retried(self):
        asset = self.make_asset("audio/proj_1_voice.mp3")
        with _project_lock(1, removing=False):
            self.assertEqual(self.client.delete(self.endpoint).status_code, 409)
        self.assertTrue(asset.is_file())
        with patch.object(Path, "unlink", side_effect=PermissionError("fixture file in use")):
            first = self.client.delete(self.endpoint).json()
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["data"]["pending_files"], 1)
        self.assertEqual(self.client.get(self.endpoint).json()["status"], "error")
        retry = self.client.delete(self.endpoint).json()
        self.assertEqual(retry["status"], "success")
        self.assertEqual(retry["data"]["deleted_files"], 1)
        self.assertEqual(self.client.delete(self.endpoint).json()["data"]["deleted_files"], 0)
