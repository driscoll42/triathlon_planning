"""Shared environment, logging and optional-progress-bar setup for the TrainingPeaks tooling.

Split from the former single-file ``triplan.io.trainingpeaks`` (TASK-090); behaviour unchanged.
"""

import logging
import os

from dotenv import load_dotenv

from triplan.paths import CONFIG_DIR

# Optional tqdm for progress bar
try:
    from tqdm import tqdm
except ImportError:
    tqdm = None

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("sync_8020_to_tp")

# Credentials live only in config/ under the repo root (CLAUDE.md credential hygiene; TASK-031).
for env_path in [
    str(CONFIG_DIR / ".env"),
    str(CONFIG_DIR / "trainingpeak.env"),
]:
    if os.path.exists(env_path):
        load_dotenv(env_path)


SOURCE_URL = "https://www.8020endurance.com/8020-workout-library/"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

