"""Discovery utilities for querying Ishaara AI endpoints and verifying metadata."""

import io
import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd
import requests

import config

logger = logging.getLogger(__name__)


def fetch_master_words(
    session: requests.Session | None = None,
    save_path: Path = config.MASTER_METADATA_PATH,
    timeout: int = 30,
) -> list[dict[str, Any]]:
    """Fetch the complete repository word index from /api/words and persist it."""
    own_session = session is None
    sess = session or config.create_http_session()
    try:
        logger.info("Fetching master word index from %s", config.WORDS_API_URL)
        resp = sess.get(config.WORDS_API_URL, timeout=(config.CONNECT_TIMEOUT, timeout))
        resp.raise_for_status()
        data = resp.json()
        if not isinstance(data, list):
            raise ValueError(f"Expected list from /api/words, got {type(data).__name__}")

        save_path.parent.mkdir(parents=True, exist_ok=True)
        save_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info("Saved %d master word records to %s", len(data), save_path)
        return data
    finally:
        if own_session:
            sess.close()


def load_or_fetch_master_words(force_refresh: bool = False) -> list[dict[str, Any]]:
    """Load cached master_metadata.json if present, otherwise fetch from /api/words."""
    if not force_refresh and config.MASTER_METADATA_PATH.exists():
        logger.info("Loading cached master metadata from %s", config.MASTER_METADATA_PATH)
        return json.loads(config.MASTER_METADATA_PATH.read_text(encoding="utf-8"))
    return fetch_master_words()


def fetch_motion_meta(
    word_id: str,
    actor_prefix: str,
    session: requests.Session | None = None,
) -> dict[str, Any] | None:
    """Fetch /api/motion-meta for a specific wordId and actor prefix."""
    own_session = session is None
    sess = session or config.create_http_session()
    try:
        resp = sess.get(
            config.MOTION_META_URL,
            params={"wordId": word_id, "actor": actor_prefix},
            timeout=(config.CONNECT_TIMEOUT, config.READ_TIMEOUT),
        )
        if resp.status_code != 200:
            return None
        return resp.json()
    finally:
        if own_session:
            sess.close()


def fetch_parquet_identity(
    word_id: str,
    parquet_filename: str,
    session: requests.Session | None = None,
) -> dict[str, Any] | None:
    """Download a Parquet file in memory and extract its identity columns."""
    own_session = session is None
    sess = session or config.create_http_session()
    url = config.PARQUET_URL_TEMPLATE.format(
        word_id=word_id,
        parquet_filename=parquet_filename,
    )
    try:
        resp = sess.get(url, timeout=(config.CONNECT_TIMEOUT, config.READ_TIMEOUT))
        if resp.status_code != 200:
            return None
        df = pd.read_parquet(
            io.BytesIO(resp.content),
            columns=["word_id", "sign_word", "actor", "video_filename"],
        )
        if df.empty:
            return None
        row = df.iloc[0]
        return {
            "word_id": str(row["word_id"]),
            "sign_word": str(row["sign_word"]),
            "actor": str(row["actor"]),
            "video_filename": str(row["video_filename"]),
        }
    finally:
        if own_session:
            sess.close()
