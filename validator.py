"""Post-download integrity and signer validation for Abdulla_Sign_Language_Dataset."""

import json
import logging
from pathlib import Path
from typing import Any

import pandas as pd

import config
from downloader import is_valid_mp4_file

logger = logging.getLogger(__name__)

_OTHER_ACTOR_PREFIXES = ("la_", "ar_", "ra_", "sr_")


def validate_dataset(
    abdulla_records: list[dict[str, Any]],
    master_stats: dict[str, Any],
    dataset_dir: Path = config.DATASET_DIR,
) -> dict[str, Any]:
    """Validate every file in Abdulla_Sign_Language_Dataset/ against verified metadata."""
    expected_by_name = {rec["local_filename"]: rec for rec in abdulla_records}
    expected_names = set(expected_by_name.keys())

    all_entries = sorted(dataset_dir.iterdir()) if dataset_dir.exists() else []
    part_files = [p.name for p in all_entries if p.name.endswith(".part")]
    files_on_disk = [p for p in all_entries if p.is_file() and not p.name.endswith(".part")]
    disk_names = {p.name for p in files_on_disk}

    unexpected_files = sorted(disk_names - expected_names)
    other_signer_files = [
        name for name in disk_names if name.lower().startswith(_OTHER_ACTOR_PREFIXES)
    ]
    missing_files = sorted(expected_names - disk_names)

    zero_byte_files: list[str] = []
    invalid_mp4_files: list[dict[str, str]] = []
    non_abdulla_mapped: list[str] = []
    valid_files: list[dict[str, Any]] = []
    total_bytes = 0

    for path in files_on_disk:
        size = path.stat().st_size
        total_bytes += size
        if size == 0:
            zero_byte_files.append(path.name)

        ok, reason = is_valid_mp4_file(path)
        if not ok:
            invalid_mp4_files.append({"filename": path.name, "reason": reason})

        rec = expected_by_name.get(path.name)
        if rec:
            if (
                rec["actor"].strip().lower() != config.TARGET_ACTOR_NAME.lower()
                or rec["actor_prefix"].strip().lower() != config.TARGET_ACTOR_PREFIX
                or not rec["video_filename"].lower().startswith(f"{config.TARGET_ACTOR_PREFIX}_")
            ):
                non_abdulla_mapped.append(path.name)
            elif ok:
                valid_files.append({"filename": path.name, "word_id": rec["word_id"], "size": size})

    report_failed_count = 0
    if config.FAILED_DOWNLOADS_CSV.exists():
        df_failed = pd.read_csv(config.FAILED_DOWNLOADS_CSV, encoding="utf-8-sig")
        report_failed_count = len(df_failed)

    validation_passed = (
        len(unexpected_files) == 0
        and len(other_signer_files) == 0
        and len(non_abdulla_mapped) == 0
        and len(zero_byte_files) == 0
        and len(invalid_mp4_files) == 0
        and len(part_files) == 0
        and len(missing_files) == 0
        and report_failed_count == 0
        and len(valid_files) == len(abdulla_records)
    )

    result = {
        "validation_passed": validation_passed,
        "total_vocabulary_words": master_stats.get("total_master_words", 0),
        "total_abdulla_recordings": len(abdulla_records),
        "valid_abdulla_videos_on_disk": len(valid_files),
        "missing_files_count": len(missing_files),
        "failed_downloads_count": report_failed_count,
        "unexpected_files_count": len(unexpected_files),
        "other_signer_files_count": len(other_signer_files),
        "non_abdulla_mapped_count": len(non_abdulla_mapped),
        "zero_byte_files_count": len(zero_byte_files),
        "invalid_mp4_files_count": len(invalid_mp4_files),
        "leftover_part_files_count": len(part_files),
        "missing_metadata_words": master_stats.get("missing_metadata_count", 0),
        "duplicate_bengali_word_records": master_stats.get("duplicate_bengali_word_records", 0),
        "total_dataset_size_bytes": total_bytes,
        "total_dataset_size_gb": round(total_bytes / (1024 ** 3), 4),
        "missing_files_sample": missing_files[:20],
        "unexpected_files_sample": unexpected_files[:20],
        "invalid_mp4_sample": invalid_mp4_files[:20],
    }
    return result


def write_validation_report(
    validation: dict[str, Any],
    abdulla_records: list[dict[str, Any]],
) -> None:
    """Write a comprehensive Markdown validation report to reports/validation_report.md."""
    config.ensure_directories()
    missing_meta_records = [r for r in abdulla_records if r.get("missing_metadata")]

    lines = [
        "# Ishaara AI – Abdulla Sign Language Dataset Validation Report",
        "",
        f"**Overall Validation Status:** {'PASSED' if validation['validation_passed'] else 'ISSUES DETECTED'}",
        "",
        "## 1. Final Dataset Summary",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Total vocabulary words (`/api/words`) | {validation['total_vocabulary_words']:,} |",
        f"| Total Abdulla recordings in metadata | {validation['total_abdulla_recordings']:,} |",
        f"| Total successfully downloaded & verified videos | {validation['valid_abdulla_videos_on_disk']:,} |",
        f"| Total failed downloads | {validation['failed_downloads_count']:,} |",
        f"| Total missing recordings (not on disk) | {validation['missing_files_count']:,} |",
        f"| Total dataset size | {validation['total_dataset_size_gb']:.4f} GB ({validation['total_dataset_size_bytes']:,} bytes) |",
        "",
        "## 2. Integrity & Signer Isolation Checks",
        "",
        "| Check | Count | Status |",
        "|---|---|---|",
        f"| Unexpected / unmapped files in output directory | {validation['unexpected_files_count']} | {'PASS' if validation['unexpected_files_count'] == 0 else 'FAIL'} |",
        f"| Other-signer prefixed files (`la_`, `ar_`, `ra_`, `sr_`) | {validation['other_signer_files_count']} | {'PASS' if validation['other_signer_files_count'] == 0 else 'FAIL'} |",
        f"| Mapped non-Abdulla records | {validation['non_abdulla_mapped_count']} | {'PASS' if validation['non_abdulla_mapped_count'] == 0 else 'FAIL'} |",
        f"| Zero-byte files | {validation['zero_byte_files_count']} | {'PASS' if validation['zero_byte_files_count'] == 0 else 'FAIL'} |",
        f"| Non-MP4 / HTML / corrupt header files | {validation['invalid_mp4_files_count']} | {'PASS' if validation['invalid_mp4_files_count'] == 0 else 'FAIL'} |",
        f"| Leftover `.part` temporary files | {validation['leftover_part_files_count']} | {'PASS' if validation['leftover_part_files_count'] == 0 else 'FAIL'} |",
        "",
        "## 3. Metadata Notes (Empty & Duplicate Bengali Words)",
        "",
        f"- **Records with empty `sign_word` in upstream metadata:** {validation['missing_metadata_words']}",
        f"- **Duplicate Bengali word records disambiguated with `_{{word_id}}`:** {validation['duplicate_bengali_word_records']}",
        "",
    ]

    if missing_meta_records:
        lines.extend(
            [
                "### Records with Empty `sign_word` Upstream",
                "",
                "These records are verified Abdulla videos (`actor == \"Abdulla\"`, `actor_prefix == \"ab\"`) whose `banglaWord` / Parquet `sign_word` is empty upstream. They were saved under safe fallback names:",
                "",
                "| `word_id` | `video_filename` | Saved As |",
                "|---|---|---|",
            ]
        )
        for rec in missing_meta_records:
            lines.append(
                f"| {rec['word_id']} | `{rec['video_filename']}` | `{rec['local_filename']}` |"
            )
        lines.append("")

    if validation["missing_files_sample"]:
        lines.extend(
            [
                "### Missing Files Sample",
                "",
                *[f"- `{name}`" for name in validation["missing_files_sample"]],
                "",
            ]
        )

    if validation["invalid_mp4_sample"]:
        lines.extend(
            [
                "### Invalid MP4 Files Sample",
                "",
                *[f"- `{item['filename']}`: {item['reason']}" for item in validation["invalid_mp4_sample"]],
                "",
            ]
        )

    config.VALIDATION_REPORT_MD.write_text("\n".join(lines), encoding="utf-8")
    logger.info("Wrote validation report to %s", config.VALIDATION_REPORT_MD)
