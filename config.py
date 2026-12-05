"""Central configuration and HTTP session utilities for the Ishaara AI downloader."""

from pathlib import Path
import requests
from requests.adapters import HTTPAdapter
import truststore

# Inject the OS trust store so Python verifies ishaara.ai's Sectigo certificate chain cleanly.
truststore.inject_into_ssl()

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
PARTS_DIR = DATA_DIR / ".parts"
REPORTS_DIR = PROJECT_ROOT / "reports"
DATASET_DIR = PROJECT_ROOT / "Abdulla_Sign_Language_Dataset"

MASTER_METADATA_PATH = DATA_DIR / "master_metadata.json"
ABDULLA_METADATA_CSV = DATA_DIR / "abdulla_metadata.csv"
ABDULLA_METADATA_JSON = DATA_DIR / "abdulla_metadata.json"

DOWNLOAD_REPORT_CSV = REPORTS_DIR / "download_report.csv"
FAILED_DOWNLOADS_CSV = REPORTS_DIR / "failed_downloads.csv"
DOWNLOAD_SUMMARY_JSON = REPORTS_DIR / "download_summary.json"
RESEARCH_REPORT_MD = REPORTS_DIR / "research_report.md"
VALIDATION_REPORT_MD = REPORTS_DIR / "validation_report.md"
DOWNLOADER_LOG_FILE = REPORTS_DIR / "downloader.log"

BASE_URL = "https://ishaara.ai"
WORDS_API_URL = f"{BASE_URL}/api/words"
MOTION_META_URL = f"{BASE_URL}/api/motion-meta"
VIDEO_URL_TEMPLATE = f"{BASE_URL}/data/video/{{word_id}}/{{video_filename}}"
PARQUET_URL_TEMPLATE = f"{BASE_URL}/data/parquet/{{word_id}}/{{parquet_filename}}"

TARGET_ACTOR_NAME = "Abdulla"
TARGET_ACTOR_PREFIX = "ab"

DEFAULT_WORKERS = 5
CONNECT_TIMEOUT = 15
READ_TIMEOUT = 60
MAX_RETRIES = 5
BACKOFF_BASE_SECONDS = 1.5
CHUNK_SIZE = 65536

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def ensure_directories() -> None:
    """Create output directories if they do not exist."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    PARTS_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    DATASET_DIR.mkdir(parents=True, exist_ok=True)


def create_http_session(pool_maxsize: int = 10) -> requests.Session:
    """Create a configured requests Session with connection pooling."""
    session = requests.Session()
    session.headers.update({"User-Agent": USER_AGENT})
    adapter = HTTPAdapter(pool_connections=pool_maxsize, pool_maxsize=pool_maxsize)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session
