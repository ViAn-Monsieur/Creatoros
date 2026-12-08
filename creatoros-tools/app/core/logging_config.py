import logging
import os
from pathlib import Path
from app.core.config import LOG_DIR

Path(LOG_DIR).mkdir(parents=True, exist_ok=True)

def setup_logging():
    log_file = os.path.join(LOG_DIR, "crawler.log")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(name)s | %(levelname)s | %(message)s",
        handlers=[
            logging.FileHandler(log_file, encoding="utf-8"),
            logging.StreamHandler()
        ],
        force=True
        )