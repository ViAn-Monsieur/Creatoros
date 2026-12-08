"""Google Gemini Imagen AI Image Provider (with fast circuit-breaker cooldown)."""

import hashlib
import io
import logging
import os
import time
from pathlib import Path

from PIL import Image

from app.tools.visual_providers.base import BaseVisualProvider, VisualAsset

logger = logging.getLogger("creatoros.visual_providers.imagen")


class GeminiImagenProvider(BaseVisualProvider):
    """Generates poetic/symbolic AI art via Google GenAI Imagen API."""

    name = "gemini_imagen"
    _global_cooldown_until: float = 0.0

    def is_available(self) -> bool:
        if time.monotonic() < GeminiImagenProvider._global_cooldown_until:
            return False
        return bool(os.getenv("GEMINI_API_KEY", "").strip())

    def fetch(
        self,
        prompt: str,
        keywords: list[str],
        want_type: str,
        out_path: Path,
        seen_hashes: set[str],
    ) -> VisualAsset | None:
        if want_type == "video" or not self.is_available():
            return None

        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        model_name = os.getenv("GEMINI_IMAGEN_MODEL", "imagen-3.0-generate-002")

        try:
            from google import genai

            client = genai.Client(api_key=api_key)
            result = client.models.generate_images(
                model=model_name,
                prompt=prompt[:500],
                config={"number_of_images": 1, "aspect_ratio": "9:16"},
            )
            generated = getattr(result, "generated_images", None) or []
            if not generated:
                return None

            raw_bytes = generated[0].image.image_bytes
            digest = hashlib.sha256(raw_bytes).hexdigest()
            if digest in seen_hashes:
                return None

            with Image.open(io.BytesIO(raw_bytes)) as im:
                out_path.parent.mkdir(parents=True, exist_ok=True)
                im.convert("RGB").save(out_path, format="JPEG", quality=90)

            seen_hashes.add(digest)
            return VisualAsset(
                media_type="image",
                file_path=str(out_path),
                provider=self.name,
                source_url=f"imagen://{model_name}",
                sha256=digest,
            )
        except Exception as exc:
            err_msg = str(exc)
            if any(
                tok in err_msg.lower()
                for tok in ("enterprise agent platform", "not supported", "429", "quota", "403", "404")
            ):
                # Avoid wasting 5s x 10 scenes when key does not support Imagen or quota is exhausted
                GeminiImagenProvider._global_cooldown_until = time.monotonic() + 600.0
            logger.warning("[gemini_imagen] Unavailable or rate-limited (circuit cooldown active): %s", exc)
            return None
