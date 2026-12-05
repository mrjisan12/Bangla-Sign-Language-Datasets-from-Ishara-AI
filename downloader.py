"""Thread-pooled, resumable MP4 downloader for verified Abdulla sign videos."""

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import logging
import os
from pathlib import Path
import random
import threading
import time
from typing import Any

import pandas as pd
import requests

import config

logger = logging.getLogger(__name__)

REPORT_COLUMNS = [
    "word_id",
    "sign_word",
    "actor",
    "video_filename",
    "video_url",
    "local_filename",
    "download_status",
    "file_size",
    "error_message",
]

_THREAD_LOCAL = threading.local()
_HTML_OR_TEXT_PREFIXES = (b"<!doctype", b"<html", b"<?xml", b"{", b"[", b"<head", b"<body")


def _get_thread_session(pool_size: int) -> requests.Session:
    """Return a per-thread reusable requests Session."""
    session = getattr(_THREAD_LOCAL, "session", None)
    if session is None:
        session = config.create_http_session(pool_maxsize=max(4, pool_size))
        _THREAD_LOCAL.session = session
    return session


def is_valid_mp4_file(path: Path) -> tuple[bool, str]:
    """Check that a file is non-empty, not HTML/JSON, and has an ISO BMFF MP4 header."""
    if not path.exists() or not path.is_file():
        return False, "file_missing"
    size = path.stat().st_size
    if size < 512:
        return False, f"file_too_small ({size} bytes)"
    with path.open("rb") as fh:
        header = fh.read(32)
    stripped = header.lstrip().lower()
    if any(stripped.startswith(prefix) for prefix in _HTML_OR_TEXT_PREFIXES):
        return False, "html_or_text_payload"
    if len(header) >= 8 and header[4:8] == b"ftyp":
        return True, "ok"
    return False, f"invalid_mp4_header ({header[:12]!r})"


def _parse_retry_after(header_value: str | None) -> float | None:
    """Parse an HTTP Retry-After header (seconds or HTTP-date)."""
    if not header_value:
        return None
    val = header_value.strip()
    if val.isdigit():
        return float(val)
    try:
        dt = parsedate_to_datetime(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(delta, 0.0)
    except (TypeError, ValueError):
        return None


def _parse_total_from_content_range(content_range: str | None) -> int | None:
    """Extract total byte length from a Content-Range header like 'bytes 100-999/1000'."""
    if not content_range or "/" not in content_range:
        return None
    total_part = content_range.rsplit("/", 1)[-1].strip()
    if total_part.isdigit():
        return int(total_part)
    return None


def _atomic_replace_with_retry(src: Path, dst: Path, attempts: int = 12) -> None:
    """Rename src to dst, retrying transient Windows file locks (WinError 32)."""
    for idx in range(1, attempts + 1):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if idx == attempts:
                raise
            time.sleep(min(0.2 * idx, 2.0))


class AbdullaDownloader:
    """Downloads verified Abdulla videos with concurrency, retries, and resume."""

    def __init__(
        self,
        records: list[dict[str, Any]],
        master_stats: dict[str, Any],
        workers: int = config.DEFAULT_WORKERS,
        dataset_dir: Path = config.DATASET_DIR,
    ) -> None:
        self.all_records = records
        self.master_stats = master_stats
        self.workers = max(1, workers)
        self.dataset_dir = dataset_dir
        self._lock = threading.Lock()
        self._rate_limit_until = 0.0
        self._progress_counts = {
            "downloaded": 0,
            "already_downloaded": 0,
            "failed": 0,
        }

    def _wait_if_rate_limited(self) -> None:
        with self._lock:
            wait_for = self._rate_limit_until - time.monotonic()
        if wait_for > 0:
            time.sleep(wait_for)

    def _register_rate_limit(self, delay_seconds: float) -> None:
        with self._lock:
            target = time.monotonic() + delay_seconds
            if target > self._rate_limit_until:
                self._rate_limit_until = target

    @staticmethod
    def _is_strictly_abdulla(record: dict[str, Any]) -> bool:
        """Final pre-download signer guard."""
        actor = str(record.get("actor") or "").strip().lower()
        prefix = str(record.get("actor_prefix") or "").strip().lower()
        video_file = str(record.get("video_filename") or "").strip().lower()
        return (
            actor == config.TARGET_ACTOR_NAME.lower()
            and prefix == config.TARGET_ACTOR_PREFIX
            and video_file.startswith(f"{config.TARGET_ACTOR_PREFIX}_")
        )

    def _download_single(self, record: dict[str, Any]) -> dict[str, Any]:
        """Download and verify a single Abdulla video record."""
        word_id = str(record["word_id"])
        sign_word = str(record["sign_word"])
        actor = str(record["actor"])
        video_filename = str(record["video_filename"])
        video_url = str(record["video_url"])
        local_filename = str(record["local_filename"])

        base_row = {
            "word_id": word_id,
            "sign_word": sign_word,
            "actor": actor,
            "video_filename": video_filename,
            "video_url": video_url,
            "local_filename": local_filename,
        }

        if not self._is_strictly_abdulla(record):
            logger.error("Rejected non-Abdulla record word_id=%s actor=%s", word_id, actor)
            return {
                **base_row,
                "download_status": "rejected_non_abdulla",
                "file_size": 0,
                "error_message": f"Actor validation failed: {actor!r}",
            }

        final_path = self.dataset_dir / local_filename
        part_path = config.PARTS_DIR / f"{word_id}.part"
        legacy_part_path = self.dataset_dir / f"{local_filename}.part"
        if legacy_part_path.exists():
            try:
                legacy_part_path.unlink(missing_ok=True)
            except OSError:
                pass

        if final_path.exists():
            ok, reason = is_valid_mp4_file(final_path)
            if ok:
                if part_path.exists():
                    part_path.unlink(missing_ok=True)
                return {
                    **base_row,
                    "download_status": "already_downloaded",
                    "file_size": final_path.stat().st_size,
                    "error_message": "",
                }
            logger.warning("Removing invalid existing file %s (%s)", final_path.name, reason)
            final_path.unlink(missing_ok=True)

        session = _get_thread_session(self.workers)
        last_error = "unknown_error"

        for attempt in range(1, config.MAX_RETRIES + 1):
            self._wait_if_rate_limited()
            existing_part_size = part_path.stat().st_size if part_path.exists() else 0
            headers: dict[str, str] = {}
            if existing_part_size > 0:
                headers["Range"] = f"bytes={existing_part_size}-"

            try:
                with session.get(
                    video_url,
                    headers=headers,
                    stream=True,
                    timeout=(config.CONNECT_TIMEOUT, config.READ_TIMEOUT),
                ) as resp:
                    if resp.status_code == 429:
                        retry_after = _parse_retry_after(resp.headers.get("Retry-After"))
                        backoff = retry_after if retry_after is not None else (
                            config.BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)) + random.uniform(0.2, 1.0)
                        )
                        last_error = f"HTTP 429 rate limited (retry after {backoff:.1f}s)"
                        logger.warning("word_id=%s %s", word_id, last_error)
                        self._register_rate_limit(backoff)
                        continue

                    if resp.status_code == 416:
                        # Check if .part is already complete via HEAD before discarding.
                        head_resp = session.head(
                            video_url, timeout=(config.CONNECT_TIMEOUT, config.READ_TIMEOUT)
                        )
                        cl = head_resp.headers.get("Content-Length")
                        if (
                            cl
                            and cl.isdigit()
                            and existing_part_size == int(cl)
                            and is_valid_mp4_file(part_path)[0]
                        ):
                            _atomic_replace_with_retry(part_path, final_path)
                            return {
                                **base_row,
                                "download_status": "downloaded",
                                "file_size": existing_part_size,
                                "error_message": "",
                            }
                        part_path.unlink(missing_ok=True)
                        last_error = "HTTP 416 Range Not Satisfiable (restarting clean)"
                        continue

                    if resp.status_code in (500, 502, 503, 504):
                        last_error = f"HTTP {resp.status_code} server error"
                        time.sleep(config.BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)))
                        continue

                    if resp.status_code not in (200, 206):
                        last_error = f"HTTP {resp.status_code}"
                        logger.error("word_id=%s failed with %s", word_id, last_error)
                        break

                    content_type = (resp.headers.get("Content-Type") or "").lower()
                    if "text/html" in content_type or "application/json" in content_type:
                        last_error = f"Unexpected Content-Type: {content_type}"
                        part_path.unlink(missing_ok=True)
                        break

                    resuming = resp.status_code == 206 and existing_part_size > 0
                    if resuming:
                        expected_total = _parse_total_from_content_range(
                            resp.headers.get("Content-Range")
                        )
                        mode = "ab"
                    else:
                        cl = resp.headers.get("Content-Length")
                        expected_total = int(cl) if cl and cl.isdigit() else None
                        mode = "wb"

                    with part_path.open(mode) as out_fh:
                        for chunk in resp.iter_content(chunk_size=config.CHUNK_SIZE):
                            if chunk:
                                out_fh.write(chunk)

                    actual_size = part_path.stat().st_size if part_path.exists() else 0
                    if actual_size == 0:
                        part_path.unlink(missing_ok=True)
                        last_error = "empty_response (0 bytes)"
                        continue

                    if expected_total is not None and actual_size != expected_total:
                        last_error = (
                            f"incomplete_transfer (got {actual_size} of {expected_total} bytes)"
                        )
                        time.sleep(config.BACKOFF_BASE_SECONDS * attempt)
                        continue

                    valid, reason = is_valid_mp4_file(part_path)
                    if not valid:
                        part_path.unlink(missing_ok=True)
                        last_error = f"invalid_video_content: {reason}"
                        continue

                    _atomic_replace_with_retry(part_path, final_path)
                    return {
                        **base_row,
                        "download_status": "downloaded",
                        "file_size": actual_size,
                        "error_message": "",
                    }

            except (requests.RequestException, OSError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                logger.warning(
                    "Attempt %d/%d failed for word_id=%s (%s): %s",
                    attempt,
                    config.MAX_RETRIES,
                    word_id,
                    local_filename,
                    last_error,
                )
                time.sleep(config.BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)))

        return {
            **base_row,
            "download_status": "failed",
            "file_size": 0,
            "error_message": last_error,
        }

    def _print_progress(self, total: int, completed: int, force: bool = False) -> None:
        if not force and completed % 25 != 0 and completed != total:
            return
        pct = int((completed / total) * 100) if total else 100
        bar_len = 20
        filled = int((completed / total) * bar_len) if total else bar_len
        bar = "█" * filled + "░" * (bar_len - filled)
        remaining = total - completed
        print(
            f"[{bar}] {pct:3d}% | Done: {completed}/{total} | "
            f"Downloaded: {self._progress_counts['downloaded']} | "
            f"Skipped: {self._progress_counts['already_downloaded']} | "
            f"Failed: {self._progress_counts['failed']} | "
            f"Remaining: {remaining}",
            flush=True,
        )

    def run(self, subset_records: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        """Execute downloads for all verified Abdulla records (or a target subset)."""
        config.ensure_directories()
        targets = [
            rec
            for rec in (subset_records if subset_records is not None else self.all_records)
            if str(rec.get("actor") or "").strip().lower() == config.TARGET_ACTOR_NAME.lower()
        ]
        total = len(targets)

        print("\nIshaara AI – Abdulla Dataset Downloader\n")
        print(f"Master vocabulary:       {self.master_stats.get('total_master_words', 0)}")
        print(f"Abdulla recordings:      {self.master_stats.get('total_abdulla_recordings', 0)}")
        print(f"Target queue this run:   {total}")
        print(f"Concurrent workers:      {self.workers}\n")

        results_by_word_id: dict[str, dict[str, Any]] = {}
        completed = 0
        start_time = time.monotonic()

        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            future_map = {
                executor.submit(self._download_single, rec): rec["word_id"]
                for rec in targets
            }
            for future in as_completed(future_map):
                wid = future_map[future]
                try:
                    res = future.result()
                except Exception as exc:  # Defensive fallback; _download_single handles expected errors.
                    logger.exception("Unhandled error downloading word_id=%s", wid)
                    rec = next(r for r in targets if r["word_id"] == wid)
                    res = {
                        "word_id": wid,
                        "sign_word": rec["sign_word"],
                        "actor": rec["actor"],
                        "video_filename": rec["video_filename"],
                        "video_url": rec["video_url"],
                        "local_filename": rec["local_filename"],
                        "download_status": "failed",
                        "file_size": 0,
                        "error_message": f"Unhandled exception: {exc}",
                    }

                results_by_word_id[wid] = res
                with self._lock:
                    completed += 1
                    status = res["download_status"]
                    if status == "downloaded":
                        self._progress_counts["downloaded"] += 1
                    elif status == "already_downloaded":
                        self._progress_counts["already_downloaded"] += 1
                    else:
                        self._progress_counts["failed"] += 1
                    self._print_progress(total, completed, force=(completed == total))

        elapsed = time.monotonic() - start_time
        ordered_results = [results_by_word_id[rec["word_id"]] for rec in targets]
        logger.info("Download run completed %d targets in %.1fs", total, elapsed)
        return ordered_results


def write_download_reports(
    all_abdulla_records: list[dict[str, Any]],
    master_stats: dict[str, Any],
    run_results: list[dict[str, Any]],
) -> dict[str, Any]:
    """Merge run results with disk state and write CSV/JSON download reports."""
    config.ensure_directories()
    result_map = {str(r["word_id"]): r for r in run_results}

    full_report_rows: list[dict[str, Any]] = []
    for rec in all_abdulla_records:
        wid = str(rec["word_id"])
        if wid in result_map:
            full_report_rows.append(result_map[wid])
            continue

        final_path = config.DATASET_DIR / rec["local_filename"]
        if final_path.exists() and is_valid_mp4_file(final_path)[0]:
            full_report_rows.append(
                {
                    "word_id": wid,
                    "sign_word": rec["sign_word"],
                    "actor": rec["actor"],
                    "video_filename": rec["video_filename"],
                    "video_url": rec["video_url"],
                    "local_filename": rec["local_filename"],
                    "download_status": "already_downloaded",
                    "file_size": final_path.stat().st_size,
                    "error_message": "",
                }
            )
        else:
            full_report_rows.append(
                {
                    "word_id": wid,
                    "sign_word": rec["sign_word"],
                    "actor": rec["actor"],
                    "video_filename": rec["video_filename"],
                    "video_url": rec["video_url"],
                    "local_filename": rec["local_filename"],
                    "download_status": "pending",
                    "file_size": 0,
                    "error_message": "Not yet downloaded",
                }
            )

    df_report = pd.DataFrame(full_report_rows, columns=REPORT_COLUMNS)
    df_report.to_csv(config.DOWNLOAD_REPORT_CSV, index=False, encoding="utf-8-sig")

    df_failed = df_report[
        df_report["download_status"].isin(["failed", "rejected_non_abdulla"])
    ]
    df_failed.to_csv(config.FAILED_DOWNLOADS_CSV, index=False, encoding="utf-8-sig")

    downloaded_count = int((df_report["download_status"] == "downloaded").sum())
    already_count = int((df_report["download_status"] == "already_downloaded").sum())
    failed_count = int(len(df_failed))
    pending_count = int((df_report["download_status"] == "pending").sum())
    total_size_bytes = int(
        df_report.loc[
            df_report["download_status"].isin(["downloaded", "already_downloaded"]),
            "file_size",
        ].sum()
    )

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_master_words": master_stats.get("total_master_words", 0),
        "total_abdulla_recordings": master_stats.get("total_abdulla_recordings", 0),
        "successfully_downloaded": downloaded_count,
        "already_downloaded": already_count,
        "total_available_on_disk": downloaded_count + already_count,
        "failed": failed_count,
        "pending": pending_count,
        "missing_metadata": master_stats.get("missing_metadata_count", 0),
        "duplicate_bengali_words": master_stats.get("duplicate_bengali_word_records", 0),
        "total_dataset_size_bytes": total_size_bytes,
        "total_dataset_size_gb": round(total_size_bytes / (1024 ** 3), 4),
    }
    config.DOWNLOAD_SUMMARY_JSON.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return summary
