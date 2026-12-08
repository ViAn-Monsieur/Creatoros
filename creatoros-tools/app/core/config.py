import os
from dotenv import load_dotenv
from pathlib import Path
load_dotenv()

BASE_DIR = Path(__file__).resolve().parents[2]

OUTPUT_DIR = BASE_DIR / "output"
LOG_DIR = BASE_DIR / "logs"
IMAGE_DIR = OUTPUT_DIR / "images"

MAX_ARTICLES_PER_SOURCE = int(os.getenv("MAX_ARTICLES_PER_SOURCE", "2"))
MIN_CONTENT_LENGTH = int(os.getenv("MIN_CONTENT_LENGTH", "500"))
REQUEST_TIMEOUT = int(os.getenv("REQUEST_TIMEOUT", "25"))
MAX_HTML_MB = int(os.getenv("MAX_HTML_MB", "8"))
DOWNLOAD_IMAGES = os.getenv("DOWNLOAD_IMAGES", "false").lower() == "true"
MAX_IMAGES_PER_ARTICLE = int(os.getenv("MAX_IMAGES_PER_ARTICLE", "20"))
PUSH_TO_SPRING = os.getenv("PUSH_TO_SPRING", "false").lower() == "true"
SPRING_API_URL = os.getenv("SPRING_API_URL", "http://localhost:8080/api/news/import")
SPRING_API_TOKEN = os.getenv("SPRING_API_TOKEN", "")
GEMINI_FALLBACK_MODELS: list[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
]
RSS_SOURCES = {
    "VnExpress": {
        "enabled": os.getenv("ENABLE_VNEXPRESS", "true").lower() == "true",
        "feeds": ["https://vnexpress.net/rss/tin-moi-nhat.rss"],
        "domains": {"vnexpress.net"},
    },
    "Tuoi Tre": {
        "enabled": os.getenv("ENABLE_TUOITRE", "true").lower() == "true",
        "feeds": ["https://tuoitre.vn/rss/tin-moi-nhat.rss"],
        "domains": {"tuoitre.vn"},
    },
    "Thanh Nien": {
        "enabled": os.getenv("ENABLE_THANHNIEN", "true").lower() == "true",
        "feeds": ["https://thanhnien.vn/rss/home.rss"],
        "domains": {"thanhnien.vn"},
    },
    "Dan Tri": {
        "enabled": os.getenv("ENABLE_DANTRI", "true").lower() == "true",
        "feeds": ["https://dantri.com.vn/rss.htm"],
        "domains": {"dantri.com.vn"},
    },
}

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)



class Settings:

    def __init__(self):
        self.GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")

        self.GEMINI_MODEL = os.getenv(
            "GEMINI_MODEL",
            "gemini-3.5-flash"
        )

        # Đọc danh sách model dự phòng từ .env
        fallback_value = os.getenv(
            "GEMINI_FALLBACK_MODELS",
            "gemini-3.5-flash-lite,gemini-3.7-flash,gemini-3.8-flash"
        )

        # Chuyển chuỗi thành danh sách
        self.GEMINI_FALLBACK_MODELS = [
            model.strip()
            for model in fallback_value.split(",")
            if model.strip()
        ]

        # Loại bỏ model chính khỏi danh sách dự phòng
        self.GEMINI_FALLBACK_MODELS = [
            model
            for model in self.GEMINI_FALLBACK_MODELS
            if model != self.GEMINI_MODEL
        ]

        self.GEMINI_TEMPERATURE = float(
            os.getenv("GEMINI_TEMPERATURE", "0.2")
        )

        self.GEMINI_MAX_OUTPUT_TOKENS = int(
            os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "4096")
        )

    def validate(self):
        if not self.GEMINI_API_KEY:
            raise ValueError(
                "GEMINI_API_KEY chưa được cấu hình trong file .env"
            )

        if not self.GEMINI_MODEL:
            raise ValueError(
                "GEMINI_MODEL không được để trống"
            )

        if not 0 <= self.GEMINI_TEMPERATURE <= 2:
            raise ValueError(
                "GEMINI_TEMPERATURE phải nằm trong khoảng 0 đến 2"
            )

        if self.GEMINI_MAX_OUTPUT_TOKENS <= 0:
            raise ValueError(
                "GEMINI_MAX_OUTPUT_TOKENS phải lớn hơn 0"
            )


settings = Settings()
