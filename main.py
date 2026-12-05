"""CLI entry point for discovering, downloading, and validating Abdulla's dataset."""

import argparse
import json
import logging
import os
import sys

import pandas as pd

import config
import discover
import downloader
import metadata
import validator


def _acquire_single_instance_lock() -> object:
    """Prevent concurrent main.py runs from corrupting shared .part files."""
    config.ensure_directories()
    lock_path = config.DATA_DIR / ".downloader.lock"
    fh = lock_path.open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        fh.close()
        raise RuntimeError(
            f"Another downloader instance is already running (lock: {lock_path})."
        ) from exc
    return fh


def _configure_logging() -> None:
    config.ensure_directories()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(config.DOWNLOADER_LOG_FILE, encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Ishaara AI – Abdulla Sign Language Video Dataset Downloader"
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=config.DEFAULT_WORKERS,
        help=f"Number of concurrent download workers (default: {config.DEFAULT_WORKERS})",
    )
    parser.add_argument(
        "--refresh-metadata",
        action="store_true",
        help="Re-fetch /api/words even if data/master_metadata.json exists",
    )
    parser.add_argument(
        "--discover-only",
        action="store_true",
        help="Fetch and build metadata files only without downloading videos",
    )
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Only retry entries listed in reports/failed_downloads.csv",
    )
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Only run post-download validation and update reports/validation_report.md",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional limit on number of videos to download (for smoke testing)",
    )
    parser.add_argument(
        "--pending-limit",
        type=int,
        default=None,
        help="Download at most N videos not yet valid on disk (useful for bounded batches)",
    )
    return parser.parse_args()


def main() -> int:
    _configure_logging()
    args = parse_args()
    logger = logging.getLogger("main")
    lock_fh = None
    if not args.discover_only and not args.validate_only:
        lock_fh = _acquire_single_instance_lock()

    try:
        return _run_cli(args, logger)
    finally:
        if lock_fh is not None:
            lock_fh.close()


def _run_cli(args: argparse.Namespace, logger: logging.Logger) -> int:

    master_words = discover.load_or_fetch_master_words(force_refresh=args.refresh_metadata)
    abdulla_records, master_stats = metadata.build_abdulla_metadata(master_words)
    metadata.save_abdulla_metadata(abdulla_records)
    logger.info("Metadata stats: %s", json.dumps(master_stats, ensure_ascii=False))

    if args.discover_only:
        print(json.dumps(master_stats, ensure_ascii=False, indent=2))
        return 0

    if not args.validate_only:
        subset = None
        if args.retry_failed:
            if not config.FAILED_DOWNLOADS_CSV.exists():
                logger.info("No failed_downloads.csv found; nothing to retry.")
                subset = []
            else:
                df_failed = pd.read_csv(config.FAILED_DOWNLOADS_CSV, encoding="utf-8-sig")
                failed_ids = set(df_failed["word_id"].astype(str))
                subset = [r for r in abdulla_records if r["word_id"] in failed_ids]
                logger.info("Retrying %d failed records.", len(subset))
        elif args.pending_limit is not None:
            pending = []
            for r in abdulla_records:
                fp = config.DATASET_DIR / r["local_filename"]
                if not (fp.exists() and downloader.is_valid_mp4_file(fp)[0]):
                    pending.append(r)
            subset = pending[: max(0, args.pending_limit)]
            logger.info("Found %d pending videos; queueing %d in this batch.", len(pending), len(subset))
        elif args.limit is not None:
            subset = abdulla_records[: max(0, args.limit)]

        dl = downloader.AbdullaDownloader(
            records=abdulla_records,
            master_stats=master_stats,
            workers=args.workers,
        )
        run_results = dl.run(subset_records=subset)
        summary = downloader.write_download_reports(abdulla_records, master_stats, run_results)
        logger.info("Download summary: %s", json.dumps(summary, ensure_ascii=False))

    validation = validator.validate_dataset(abdulla_records, master_stats)
    validator.write_validation_report(validation, abdulla_records)
    print("\nValidation summary:")
    print(json.dumps(validation, ensure_ascii=False, indent=2))
    return 0 if validation["validation_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
