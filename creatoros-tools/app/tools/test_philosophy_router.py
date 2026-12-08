"""Unit tests for Module 2 (Philosophy & Reflection Shorts Creator).

Covers:
- DB CRUD (topics, scripts, review + WF-06 contents bridge)
- 4-Provider Visual Engine fallback chain mock (gemini_imagen -> flux_pollinations -> pexels -> pixabay)
- Word-level karaoke .ass subtitle generation (yellow & cyan presets)
- Audio plan + placeholder SFX + visual storyboard + real FFmpeg 3-phase mixed (image + B-roll .mp4) render
"""

import asyncio
import base64
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from PIL import Image

from app.db.database import get_connection, init_db
from app.tools.philosophy_media_router import (
    PhilosophyTTSRequest,
    TTSPreviewRequest,
    _apply_podcast_mastering,
    _synthesize_four_tier_tts,
    clear_elevenlabs_voices_cache,
)
from app.tools.philosophy_render_router import generate_ass_subtitles
from app.tools.philosophy_visual_router import (
    _synthesize_surreal_landscape_emergency,
    is_rich_non_monochrome_image,
)
from app.tools.visual_providers.base import BaseVisualProvider, VisualAsset
from app.tools.visual_providers.flux_pollinations_provider import FluxPollinationsProvider
from app.tools.visual_providers.manager import VisualProviderManager
from tool_server import app


class _FailingProvider(BaseVisualProvider):
    def __init__(self, name: str, available: bool = True):
        self.name = name
        self._available = available

    def is_available(self) -> bool:
        return self._available

    def fetch(self, prompt, keywords, want_type, out_path, seen_hashes):
        return None


class _MockPixabayProvider(BaseVisualProvider):
    name = "pixabay"

    def is_available(self) -> bool:
        return True

    def fetch(self, prompt, keywords, want_type, out_path, seen_hashes):
        seed = abs(hash(str(out_path))) % 97
        _synthesize_surreal_landscape_emergency(seed, out_path)
        return VisualAsset(
            media_type="image",
            file_path=str(out_path),
            provider="pixabay",
            source_url=f"https://pixabay.com/mock/{seed}",
            sha256=f"mockhash_{seed}_{out_path.name}",
        )


class TestPhilosophyRouter(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self._old_db = os.environ.get("CREATOROS_DB_PATH")
        os.environ["CREATOROS_DB_PATH"] = str(Path(self._tmpdir.name) / "test_phil.db")
        init_db()
        self.client = TestClient(app)
        self._cleanup_paths: list[Path] = []

    def tearDown(self):
        for p in self._cleanup_paths:
            p.unlink(missing_ok=True)
        if self._old_db is None:
            os.environ.pop("CREATOROS_DB_PATH", None)
        else:
            os.environ["CREATOROS_DB_PATH"] = self._old_db
        self._tmpdir.cleanup()

    def test_generate_ass_karaoke_yellow_and_cyan(self):
        words = [
            {"word": "Hôm", "start": 0.0, "end": 0.3},
            {"word": "nay", "start": 0.3, "end": 0.6},
            {"word": "chúng", "start": 0.6, "end": 0.9},
            {"word": "ta", "start": 0.9, "end": 1.2},
            {"word": "nói", "start": 1.2, "end": 1.5},
        ]
        ass_yellow = Path(self._tmpdir.name) / "y.ass"
        generate_ass_subtitles(words, ass_yellow, subtitle_style="yellow_highlight", time_offset=3.5, watermark="@TestCh")
        txt_y = ass_yellow.read_text(encoding="utf-8")
        self.assertIn("&H00D7FF&", txt_y)
        self.assertIn("@TestCh", txt_y)
        self.assertIn("0:00:03.50", txt_y)

        ass_cyan = Path(self._tmpdir.name) / "c.ass"
        generate_ass_subtitles(words, ass_cyan, subtitle_style="cyan_highlight", time_offset=0.0)
        self.assertIn("&HFFE500&", ass_cyan.read_text(encoding="utf-8"))

    def test_elevenlabs_preserves_fine_speed_steps_above_provider_limit(self):
        audio_dir = Path(self._tmpdir.name)
        output = audio_dir / "voice.mp3"
        response = MagicMock(status_code=200, content=b"fixture audio" * 100)
        with (
            patch.dict(os.environ, {"ELEVENLABS_API_KEY": "fixture-key"}),
            patch("app.tools.philosophy_media_router._PHIL_AUDIO", audio_dir),
            patch("app.tools.philosophy_media_router.validate_public_http_url", return_value=(True, "")),
            patch("app.tools.philosophy_media_router.requests.post", return_value=response) as request,
            patch("app.tools.philosophy_media_router._apply_podcast_mastering", return_value=False) as master,
            patch("app.tools.philosophy_media_router.subprocess.run") as ffmpeg,
        ):
            for speed, tempo_filter in (
                (1.21, "atempo=1.0083"),
                (1.22, "atempo=1.0167"),
                (1.25, "atempo=1.0417"),
                (4.00, "atempo=2.0000,atempo=1.6667"),
            ):
                with self.subTest(speed=speed):
                    result = asyncio.run(_synthesize_four_tier_tts(
                        "Fixture narration", "contemplative", output, "fixture",
                        preferred_provider="elevenlabs", speech_speed=speed,
                    ))
                    self.assertTrue(result["ok"])
                    self.assertEqual(result["speech_speed"], speed)
                    self.assertEqual(request.call_args.kwargs["json"]["voice_settings"]["speed"], 1.20)
                    self.assertAlmostEqual(master.call_args.args[2] * 1.20, speed)
                    self.assertIn(tempo_filter, ffmpeg.call_args.args[0])

    def test_four_times_speed_is_supported_by_both_requests_and_ffmpeg(self):
        request = PhilosophyTTSRequest(project_id=1, speech_speed=4.0)
        preview = TTSPreviewRequest(speech_speed=4.0)
        self.assertEqual(preview.speech_speed, request.speech_speed)
        audio_dir = Path(self._tmpdir.name)
        raw = audio_dir / "fixture.wav"
        output = audio_dir / "fixture.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=250:duration=8", str(raw)],
            capture_output=True,
            check=True,
        )
        self.assertTrue(_apply_podcast_mastering(raw, output, 4.0))
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(output)],
            capture_output=True,
            text=True,
            check=True,
        )
        # Mastering adds 300 ms before the audio and 500 ms after it.
        self.assertAlmostEqual(float(probe.stdout), 2.8, delta=0.15)

    def test_edge_tts_applies_remaining_speed_during_mastering(self):
        audio_dir = Path(self._tmpdir.name)
        with (
            patch("app.tools.philosophy_media_router._PHIL_AUDIO", audio_dir),
            patch("app.tools.philosophy_media_router._try_refined_edge_tts", return_value=True) as edge,
            patch("app.tools.philosophy_media_router._apply_podcast_mastering", return_value=True) as master,
        ):
            result = asyncio.run(_synthesize_four_tier_tts(
                "Fixture narration", "contemplative", audio_dir / "voice.mp3", "fixture",
                preferred_provider="edge_tts", speech_speed=4.0,
            ))
        self.assertEqual(result["tts_provider_used"], "edge_tts")
        self.assertEqual(result["speech_speed"], 4.0)
        self.assertEqual(edge.await_args.args[3], 1.30)
        self.assertAlmostEqual(master.call_args.args[2] * 1.30, 4.0)

    def test_visual_provider_fallback_chain_logs_provider_used(self):
        """Mock gemini_imagen -> flux_pollinations -> pexels failing so pixabay handles fallback."""
        t_resp = self.client.post(
            "/tools/philosophy/topics",
            json={"title_vi": "Nghịch Lý Lựa Chọn", "title_en": "Paradox of Choice", "mood": "stoic"},
        )
        pid = t_resp.json()["data"]["project_id"]
        self.client.post(
            "/tools/philosophy/scripts",
            json={
                "topic_id": pid,
                "hook_voice_line": "Hôm nay chúng ta nói về Nghịch Lý Lựa Chọn.",
                "full_narration": "Càng nhiều lựa chọn, con người càng dễ lo âu.",
                "segments": [
                    {
                        "act": 1,
                        "text": "Càng nhiều lựa chọn, ta càng dễ phân vân.",
                        "emotion": "curious",
                        "preferred_visual_type": "ai_image",
                        "visual_metaphor": "person standing at foggy crossroads",
                        "stock_keywords": ["foggy crossroads", "solitude"],
                        "camera_motion": "zoom_in",
                    }
                ],
                "social_caption": "#philosophy",
            },
        )

        mock_manager = VisualProviderManager(
            providers={
                "gemini_imagen": _FailingProvider("gemini_imagen", available=False),
                "flux_pollinations": _FailingProvider("flux_pollinations", available=True),
                "pexels": _FailingProvider("pexels", available=True),
                "pixabay": _MockPixabayProvider(),
            }
        )

        with patch("app.tools.philosophy_visual_router.get_visual_provider_manager", return_value=mock_manager):
            vis = self.client.post(
                "/tools/philosophy/assets/fetch",
                json={"project_id": pid, "visual_provider_mode": "hybrid"},
            ).json()

        self.assertEqual(vis["status"], "success")
        self.assertEqual(vis["data"]["provider_summary"].get("pixabay"), 1)

        sb_path = Path(vis["data"]["storyboard_path"])
        self._cleanup_paths.append(sb_path)
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
        scene0 = sb["scenes"][0]
        self.assertEqual(scene0["provider_used"], "pixabay")
        self.assertEqual(scene0["media_type"], "image")
        self.assertIn("gemini_imagen:skipped", scene0["attempted_providers"])
        self.assertIn("flux_pollinations:failed", scene0["attempted_providers"])
        self.assertIn("pexels:failed", scene0["attempted_providers"])
        self.assertIn("pixabay:ok(image)", scene0["attempted_providers"])

        # Confirm monochrome guard rejects solid images and accepts all hook_images + title_card_image
        solid_img = Path(self._tmpdir.name) / "solid.jpg"
        Image.new("RGB", (720, 1280), (20, 30, 40)).save(str(solid_img), format="JPEG")
        self.assertFalse(is_rich_non_monochrome_image(solid_img))

        self.assertGreaterEqual(len(sb["hook_images"]), 8)
        self.assertTrue(is_rich_non_monochrome_image(Path(sb["title_card_image"])))
        for hp in sb["hook_images"]:
            self.assertTrue(is_rich_non_monochrome_image(Path(hp)))

    def test_pollinations_provider_url_and_bearer_header(self):
        """Verify gen.pollinations.ai endpoint, model/width/height/seed params, and optional Bearer token."""
        prov = FluxPollinationsProvider()
        out_p = Path(self._tmpdir.name) / "poll_out.jpg"

        captured: list[dict] = []

        def _fake_dl(url, out_path, seen_hashes, provider_name, min_side=720, headers=None, timeout=None):
            captured.append({"url": url, "headers": headers})
            return VisualAsset(media_type="image", file_path=str(out_path), provider=provider_name, source_url=url)

        with patch.dict(
            os.environ,
            {
                "POLLINATIONS_ENABLED": "true",
                "POLLINATIONS_API_KEY": "sk_test_dummy_token",
                "POLLINATIONS_MODEL": "black-forest-labs/flux.1-schnell",
            },
            clear=False,
        ), patch("app.tools.visual_providers.flux_pollinations_provider.download_and_verify_image", side_effect=_fake_dl):
            asset = prov.fetch("moody silhouette at dusk", ["dusk"], "image", out_p, set())
            self.assertIsNotNone(asset)
            self.assertTrue(captured[0]["url"].startswith("https://gen.pollinations.ai/image/"))
            self.assertIn("model=black-forest-labs%2Fflux.1-schnell", captured[0]["url"])
            self.assertIn("width=720", captured[0]["url"])
            self.assertIn("height=1280", captured[0]["url"])
            self.assertIn("seed=", captured[0]["url"])
            self.assertEqual(captured[0]["headers"], {"Authorization": "Bearer sk_test_dummy_token"})

        # Without API key: still calls without Authorization header
        captured.clear()
        with patch.dict(os.environ, {"POLLINATIONS_ENABLED": "true", "POLLINATIONS_API_KEY": ""}, clear=False), patch(
            "app.tools.visual_providers.flux_pollinations_provider.download_and_verify_image", return_value=None
        ) as mock_dl:
            asset2 = prov.fetch("quiet rain", ["rain"], "image", out_p, set())
            self.assertIsNone(asset2)
            self.assertIsNone(mock_dl.call_args.kwargs["headers"])

    def test_philosophy_db_crud_and_mixed_broll_render(self):
        # 1. Create topic
        t_resp = self.client.post(
            "/tools/philosophy/topics",
            json={
                "title_vi": "Thuyết Cuộc Gặp Cuối Cùng",
                "title_en": "The Last Meeting Theory",
                "category": "psychology",
                "core_angle": "Mỗi cuộc gặp đều có thể là lần cuối cùng.",
                "mood": "melancholic",
                "hook_teasers": ["Spotlight", "Amor Fati", "Ikigai", "Sonder", "Stoicism", "Zeigarnik", "Hedgehog", "Thuyết Cuộc Gặp Cuối Cùng"],
            },
        )
        self.assertEqual(t_resp.status_code, 200)
        pid = t_resp.json()["data"]["project_id"]

        rec = self.client.get("/tools/philosophy/topics/recent").json()
        self.assertEqual(rec["data"]["count"], 1)

        # 2. Save 4-Act script
        s_resp = self.client.post(
            "/tools/philosophy/scripts",
            json={
                "topic_id": pid,
                "hook_voice_line": "Hôm nay chúng ta nói về Thuyết Cuộc Gặp Cuối Cùng.",
                "full_narration": "Hôm nay chúng ta nói về Thuyết Cuộc Gặp Cuối Cùng. Hãy trân trọng từng khoảnh khắc bên người thương.",
                "segments": [
                    {"act": 1, "text": "Có bao giờ bạn tự hỏi đây có phải lần cuối?", "emotion": "curious", "preferred_visual_type": "ai_image", "visual_metaphor": "empty train station dusk", "camera_motion": "zoom_in"},
                    {"act": 4, "text": "Hãy trân trọng từng khoảnh khắc hiện tại.", "emotion": "healing", "preferred_visual_type": "stock_video", "visual_metaphor": "warm sunset silhouette", "camera_motion": "zoom_out"},
                ],
                "social_caption": "Trân trọng hiện tại #philosophy #reflection",
            },
        )
        self.assertEqual(s_resp.json()["status"], "success")

        # 3. Audio plan (creates placeholder SFX if missing)
        ap = self.client.post("/tools/philosophy/audio-plan", json={"project_id": pid}).json()
        self.assertEqual(ap["status"], "success")
        self.assertTrue(Path(ap["data"]["audio_plan"]["shutter_sfx"]).is_file())

        # 4. Prepare local art assets + verify hook_images & title_card_image are real non-monochrome images
        vis = self.client.post(
            "/tools/philosophy/assets/fetch",
            json={"project_id": pid, "visual_provider_mode": "local_art"},
        ).json()
        self.assertEqual(vis["status"], "success")
        self.assertEqual(vis["data"]["hook_image_count"], 8)
        self.assertEqual(vis["data"]["scene_count"], 2)

        sb_file = Path(vis["data"]["storyboard_path"])
        self._cleanup_paths.append(sb_file)
        sb_loaded = json.loads(sb_file.read_text(encoding="utf-8"))
        self.assertIn("hook_images", sb_loaded)
        self.assertIn("title_card_image", sb_loaded)
        self.assertEqual(len(sb_loaded["hook_images"]), 8)
        self.assertTrue(is_rich_non_monochrome_image(Path(sb_loaded["title_card_image"])))
        for h_img in sb_loaded["hook_images"]:
            self.assertTrue(is_rich_non_monochrome_image(Path(h_img)), f"Hook image is monochrome or invalid: {h_img}")

        broll_mp4 = Path(self._tmpdir.name) / "mock_broll.mp4"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=1.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(broll_mp4)],
            capture_output=True,
            check=True,
        )
        with get_connection() as conn:
            row = conn.execute("SELECT storyboard_json FROM philosophy_projects WHERE id = ?", (pid,)).fetchone()
            sb = json.loads(row["storyboard_json"])
            sb["scenes"][1]["media_type"] = "video"
            sb["scenes"][1]["provider_used"] = "pexels"
            sb["scenes"][1]["asset_path"] = str(broll_mp4)
            sb["scenes"][1]["image_path"] = str(broll_mp4)
            conn.execute("UPDATE philosophy_projects SET storyboard_json = ? WHERE id = ?", (json.dumps(sb), pid))

        # 5. Inject a synthetic 2.5-second MP3 voice and render mixed image + B-roll video MP4
        voice_path = Path(self._tmpdir.name) / "mock_voice.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono", "-t", "2.5", str(voice_path)],
            capture_output=True,
            check=True,
        )
        with get_connection() as conn:
            conn.execute("UPDATE philosophy_projects SET voice_path = ?, duration_sec = 2.5 WHERE id = ?", (str(voice_path), pid))

        ren = self.client.post(
            "/tools/philosophy/render",
            json={"project_id": pid, "layout_preset": "wide_letterbox_pinned_title", "subtitle_style": "cyan_highlight"},
        ).json()
        self.assertEqual(ren["status"], "success")
        vid_path = Path(ren["data"]["video_path"])
        ass_path = Path(ren["data"]["ass_path"])
        self._cleanup_paths.extend([vid_path, ass_path])
        self.assertTrue(vid_path.is_file())
        self.assertTrue(ass_path.is_file())
        self.assertEqual(ren["data"]["image_scenes_rendered"], 1)
        self.assertEqual(ren["data"]["video_broll_scenes_rendered"], 1)
        self.assertGreaterEqual(ren["data"]["intro_duration_sec"], 4.0)
        self.assertGreaterEqual(ren["data"]["duration_sec"], 6.0)
        self.assertIn("video", ren["data"]["streams"])
        self.assertIn("audio", ren["data"]["streams"])

        # 6. Review & sync to contents table for WF-06
        rev = self.client.post(
            f"/tools/philosophy/projects/{pid}/review",
            json={"status": "APPROVED", "sync_for_publish": True},
        ).json()
        self.assertEqual(rev["status"], "success")
        self.assertIsNotNone(rev["data"]["published_content_id"])

    def test_tts_gemini_pcm_decode_and_podcast_mastering(self):
        """Verify Gemini TTS s16le 24kHz PCM -> WAV -> FFmpeg warm podcast mastering (44.1kHz stereo 192k MP3)."""
        t_resp = self.client.post(
            "/tools/philosophy/topics",
            json={"title_vi": "Đêm Tâm Sự", "title_en": "Midnight Reflection", "mood": "melancholic"},
        )
        pid = t_resp.json()["data"]["project_id"]
        self.client.post(
            "/tools/philosophy/scripts",
            json={
                "topic_id": pid,
                "hook_voice_line": "Hôm nay chúng ta nói về Đêm Tâm Sự...",
                "full_narration": "Hôm nay chúng ta nói về Đêm Tâm Sự... Có những điều chỉ đêm khuya mới nghe thấu.",
                "segments": [],
                "social_caption": "#philosophy",
            },
        )

        # 0.4s of 24kHz s16le mono PCM (24000 * 0.4 * 2 = 19200 bytes)
        raw_pcm = b"\x10\x00" * 9600
        b64_pcm = base64.b64encode(raw_pcm).decode("ascii")
        captured_req: dict = {}

        def _fake_post(url, headers=None, json=None, timeout=None):
            captured_req["url"] = url
            captured_req["json"] = json
            resp = MagicMock()
            resp.status_code = 200
            resp.json.return_value = {
                "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "audio/L16;rate=24000", "data": b64_pcm}}]}}]
            }
            return resp

        with patch.dict(os.environ, {"GEMINI_API_KEY": "dummy_gemini_key", "TTS_PROVIDER": "gemini_tts"}, clear=False), patch(
            "app.tools.philosophy_media_router.requests.post", side_effect=_fake_post
        ):
            res = self.client.post(
                "/tools/philosophy/tts",
                json={"project_id": pid, "tts_provider": "gemini_tts", "gemini_voice": "Kore"},
            ).json()

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["data"]["tts_provider_used"], "gemini_tts")
        self.assertEqual(res["data"]["tts_voice_used"], "Kore")
        voice_file = Path(res["data"]["voice_path"])
        self._cleanup_paths.append(voice_file)
        self.assertTrue(voice_file.is_file())
        self.assertGreater(res["data"]["duration_sec"], 0.8)  # 0.4s PCM + 0.3s delay + 0.5s pad

        sent_text = captured_req["json"]["contents"][0]["parts"][0]["text"]
        self.assertIn("kể chuyện TikTok", sent_text)
        self.assertNotIn("thật chậm rãi", sent_text)
        self.assertEqual(res["data"]["speech_speed"], 1.05)
        sent_voice = captured_req["json"]["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"]
        self.assertEqual(sent_voice, "Kore")

    def test_tts_fallback_chain_gemini_to_pollinations_to_edge_tts(self):
        """Verify fallback: gemini_tts (429) -> pollinations_audio (401) -> edge_tts (-10%/-3Hz), never gTTS."""
        long_text = (
            "Hôm nay chúng ta nói về sự tĩnh lặng... "
            + ("Giữa thế giới ồn ào, đôi khi dừng lại một nhịp chính là dũng khí lớn nhất. " * 6)
        ).strip()
        t_resp = self.client.post(
            "/tools/philosophy/topics",
            json={"title_vi": "Sự Tĩnh Lặng", "title_en": "Stillness", "mood": "stoic"},
        )
        pid = t_resp.json()["data"]["project_id"]
        self.client.post(
            "/tools/philosophy/scripts",
            json={"topic_id": pid, "full_narration": long_text, "segments": [], "social_caption": "#stoic"},
        )

        # Generate a tiny valid 0.5s MP3 fixture for mocked Pollinations / Edge-TTS responses
        sample_mp3 = Path(self._tmpdir.name) / "sample_stub.mp3"
        subprocess.run(
            ["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=0.5", "-c:a", "libmp3lame", str(sample_mp3)],
            capture_output=True,
            check=True,
        )
        mp3_bytes = sample_mp3.read_bytes()

        # Case A: Gemini returns 429 -> Pollinations Audio chunks succeed & concatenate
        resp_429 = MagicMock(status_code=429)
        resp_poll_ok = MagicMock(status_code=200, content=mp3_bytes, headers={"Content-Type": "audio/mpeg"})
        with patch.dict(
            os.environ,
            {"GEMINI_API_KEY": "dummy_key", "POLLINATIONS_API_KEY": "sk_poll_dummy", "TTS_PROVIDER": "gemini_tts"},
            clear=False,
        ), patch("app.tools.philosophy_media_router.requests.post", return_value=resp_429), patch(
            "app.tools.philosophy_media_router.requests.get", return_value=resp_poll_ok
        ) as mock_get:
            res_a = self.client.post("/tools/philosophy/tts", json={"project_id": pid}).json()
            self.assertEqual(res_a["status"], "success")
            self.assertEqual(res_a["data"]["tts_provider_used"], "pollinations_audio")
            self.assertGreaterEqual(mock_get.call_count, 2)  # Long narration split into >=2 chunks <=400 chars
            self._cleanup_paths.append(Path(res_a["data"]["voice_path"]))

        # Case B: Gemini (429) + Pollinations (401) -> Refined Edge-TTS (-10%, -3Hz) succeeds
        resp_401 = MagicMock(status_code=401, content=b"Unauthorized", headers={"Content-Type": "text/plain"})
        edge_calls: list[tuple] = []

        class _FakeCommunicate:
            def __init__(self, text, voice, rate="+0%", pitch="+0Hz"):
                edge_calls.append((voice, rate, pitch))

            async def save(self, out_file):
                Path(out_file).write_bytes(mp3_bytes)

        with patch.dict(os.environ, {"GEMINI_API_KEY": "dummy_key", "TTS_PROVIDER": "gemini_tts"}, clear=False), patch(
            "app.tools.philosophy_media_router.requests.post", return_value=resp_429
        ), patch("app.tools.philosophy_media_router.requests.get", return_value=resp_401), patch(
            "edge_tts.Communicate", _FakeCommunicate
        ):
            res_b = self.client.post("/tools/philosophy/tts", json={"project_id": pid, "speech_speed": 1.05}).json()
            self.assertEqual(res_b["status"], "success")
            self.assertEqual(res_b["data"]["tts_provider_used"], "edge_tts")
            self.assertEqual(edge_calls[0], ("vi-VN-HoaiMyNeural", "+5%", "-3Hz"))
            self._cleanup_paths.append(Path(res_b["data"]["voice_path"]))

    def test_elevenlabs_quota_exceeded_auto_falls_back_to_gemini_tts(self):
        """Verify ElevenLabs 429 / quota_exceeded seamlessly falls back to gemini_tts with fallback_reason."""
        t_resp = self.client.post(
            "/tools/philosophy/topics",
            json={"title_vi": "Bản Chất Thời Gian", "title_en": "Nature of Time", "mood": "contemplative"},
        )
        pid = t_resp.json()["data"]["project_id"]
        self.client.post(
            "/tools/philosophy/scripts",
            json={
                "topic_id": pid,
                "full_narration": "Hôm nay chúng ta nói về Bản Chất Thời Gian... Thời gian không trôi, chính chúng ta đang trôi.",
                "segments": [],
            },
        )

        raw_pcm = b"\x12\x00" * 9600
        b64_pcm = base64.b64encode(raw_pcm).decode("ascii")

        el_sent_body: dict = {}

        def _fake_post(url, headers=None, json=None, timeout=None):
            resp = MagicMock()
            if "api.elevenlabs.io" in url:
                el_sent_body.update(json or {})
                resp.status_code = 429
                resp.json.return_value = {"detail": {"status": "quota_exceeded", "message": "Character limit reached"}}
                resp.text = '{"detail":{"status":"quota_exceeded"}}'
                return resp
            resp.status_code = 200
            resp.json.return_value = {
                "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "audio/L16;rate=24000", "data": b64_pcm}}]}}]
            }
            return resp

        with patch.dict(
            os.environ,
            {
                "TTS_PROVIDER": "auto",
                "ELEVENLABS_API_KEY": "el_test_key",
                "GEMINI_API_KEY": "gm_test_key",
                "GEMINI_TTS_VOICE": "Aoede",
            },
            clear=False,
        ), patch("app.tools.philosophy_media_router.requests.post", side_effect=_fake_post):
            res = self.client.post(
                "/tools/philosophy/tts",
                json={"project_id": pid, "tts_provider": "auto"},
            ).json()

        self.assertEqual(res["status"], "success")
        self.assertEqual(res["data"]["tts_provider_used"], "gemini_tts")
        self.assertEqual(res["data"]["voice_id_used"], "Aoede")
        self.assertEqual(el_sent_body["voice_settings"]["speed"], 1.05)
        self.assertIn("elevenlabs_quota_exceeded", res["data"]["fallback_reason"])
        self._cleanup_paths.append(Path(res["data"]["voice_path"]))

    def test_tts_voices_catalog_and_elevenlabs_ram_cache(self):
        """Verify /tools/philosophy/tts/voices across providers + ElevenLabs subscription quota & 10-min RAM cache."""
        clear_elevenlabs_voices_cache()

        gm = self.client.get("/tools/philosophy/tts/voices?provider=gemini_tts").json()
        self.assertEqual(gm["status"], "success")
        gm_ids = {v["voice_id"] for v in gm["data"]["voices"]}
        self.assertTrue({"Aoede", "Vindemiatrix", "Kore", "Leda", "Charon", "Orus"}.issubset(gm_ids))

        pl = self.client.get("/tools/philosophy/tts/voices?provider=pollinations_audio").json()
        pl_ids = {v["voice_id"] for v in pl["data"]["voices"]}
        self.assertEqual(pl_ids, {"nova", "shimmer", "alloy", "echo", "onyx", "fable"})

        ed = self.client.get("/tools/philosophy/tts/voices?provider=edge_tts").json()
        ed_ids = {v["voice_id"] for v in ed["data"]["voices"]}
        self.assertEqual(ed_ids, {"vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"})

        get_calls: list[str] = []

        def _fake_el_get(url, headers=None, timeout=None):
            get_calls.append(url)
            resp = MagicMock(status_code=200)
            if "/v1/voices" in url:
                resp.json.return_value = {
                    "voices": [
                        {
                            "voice_id": "EXAVITQu4vr4xnSDxMaL",
                            "name": "Sarah",
                            "labels": {"gender": "female", "accent": "soft"},
                            "preview_url": "https://storage.googleapis.com/eleven-public-prod/previews/sarah.mp3",
                        }
                    ]
                }
            else:
                resp.json.return_value = {"character_count": 1550, "character_limit": 10000, "tier": "free"}
            return resp

        with patch.dict(os.environ, {"ELEVENLABS_API_KEY": "el_live_cache_test"}, clear=False), patch(
            "app.tools.philosophy_media_router.requests.get", side_effect=_fake_el_get
        ):
            el1 = self.client.get("/tools/philosophy/tts/voices?provider=elevenlabs").json()
            self.assertEqual(el1["status"], "success")
            self.assertEqual(el1["data"]["elevenlabs_subscription"]["remaining_characters"], 8450)
            self.assertEqual(len(get_calls), 2)

            # Second call within 10 minutes must hit RAM cache (0 extra HTTP requests)
            el2 = self.client.get("/tools/philosophy/tts/voices?provider=elevenlabs").json()
            self.assertEqual(el2["status"], "success")
            self.assertEqual(len(get_calls), 2)

        clear_elevenlabs_voices_cache()

    def test_tts_preview_disk_cache_and_zero_credit_url(self):
        """Verify /tools/philosophy/tts/preview caches MP3 on disk and avoids repeat API calls."""
        clear_elevenlabs_voices_cache()
        raw_pcm = b"\x14\x00" * 9600
        b64_pcm = base64.b64encode(raw_pcm).decode("ascii")

        # Ensure clean preview target before testing
        from app.tools.philosophy_media_router import _PREVIEW_AUDIO_DIR

        target_cache = _PREVIEW_AUDIO_DIR / "gemini_tts_Charon_stoic.mp3"
        target_cache.unlink(missing_ok=True)
        self._cleanup_paths.append(target_cache)

        post_count = 0

        def _fake_gemini_post(url, headers=None, json=None, timeout=None):
            nonlocal post_count
            post_count += 1
            resp = MagicMock(status_code=200)
            resp.json.return_value = {
                "candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "audio/L16;rate=24000", "data": b64_pcm}}]}}]
            }
            return resp

        with patch.dict(os.environ, {"GEMINI_API_KEY": "gm_prev_key"}, clear=False), patch(
            "app.tools.philosophy_media_router.requests.post", side_effect=_fake_gemini_post
        ):
            p1 = self.client.post(
                "/tools/philosophy/tts/preview",
                json={"provider": "gemini_tts", "voice_id": "Charon", "mood": "stoic"},
            ).json()
            self.assertEqual(p1["status"], "success")
            self.assertFalse(p1["data"]["cached"])
            self.assertTrue(Path(p1["data"]["audio_path"]).is_file())
            self.assertEqual(post_count, 1)

            # Second preview call must hit disk cache (0 API calls)
            p2 = self.client.post(
                "/tools/philosophy/tts/preview",
                json={"provider": "gemini_tts", "voice_id": "Charon", "mood": "stoic"},
            ).json()
            self.assertEqual(p2["status"], "success")
            self.assertTrue(p2["data"]["cached"])
            self.assertTrue(p2["data"]["zero_credit"])
            self.assertEqual(post_count, 1)

    def test_replace_single_scene_visual(self):
        """Verify POST /tools/philosophy/assets/replace-scene swaps one scene without altering others."""
        t_resp = self.client.post(
            "/tools/philosophy/topics",
            json={"title_vi": "Sonder", "title_en": "Sonder", "mood": "contemplative"},
        )
        pid = t_resp.json()["data"]["project_id"]
        self.client.post(
            "/tools/philosophy/scripts",
            json={
                "topic_id": pid,
                "full_narration": "Hôm nay chúng ta nói về Sonder. Mỗi người đi ngang qua đều có một cuộc đời phức tạp.",
                "segments": [
                    {"act": 1, "text": "Mỗi ánh đèn cửa sổ là một câu chuyện.", "visual_metaphor": "city windows dusk"},
                    {"act": 2, "text": "Ta chỉ là vai phụ trong đời người khác.", "visual_metaphor": "crowd motion blur"},
                ],
            },
        )
        vis = self.client.post(
            "/tools/philosophy/assets/fetch",
            json={"project_id": pid, "visual_provider_mode": "local_art"},
        ).json()
        self.assertEqual(vis["status"], "success")
        sb_path = Path(vis["data"]["storyboard_path"])
        self._cleanup_paths.append(sb_path)
        before_sb = json.loads(sb_path.read_text(encoding="utf-8"))
        scene1_before = before_sb["scenes"][0]["asset_path"]

        mock_manager = VisualProviderManager(
            providers={
                "gemini_imagen": _FailingProvider("gemini_imagen", available=False),
                "flux_pollinations": _FailingProvider("flux_pollinations", available=False),
                "pexels": _FailingProvider("pexels", available=False),
                "pixabay": _MockPixabayProvider(),
            }
        )
        with patch("app.tools.philosophy_visual_router.get_visual_provider_manager", return_value=mock_manager):
            sw = self.client.post(
                "/tools/philosophy/assets/replace-scene",
                json={"project_id": pid, "scene_no": 2, "visual_provider_mode": "hybrid"},
            ).json()

        self.assertEqual(sw["status"], "success")
        self.assertEqual(sw["data"]["scene_no"], 2)
        self.assertEqual(sw["data"]["provider_used"], "pixabay")
        self._cleanup_paths.append(Path(sw["data"]["asset_path"]))

        after_sb = json.loads(sb_path.read_text(encoding="utf-8"))
        self.assertEqual(after_sb["scenes"][0]["asset_path"], scene1_before)
        self.assertEqual(after_sb["scenes"][1]["provider_used"], "pixabay")


if __name__ == "__main__":
    unittest.main()
