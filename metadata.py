"""Build and validate the Abdulla-only master metadata dataset."""

from collections import Counter
import json
import logging
import re
import unicodedata
from typing import Any

import pandas as pd

import config
import discover

logger = logging.getLogger(__name__)

# Windows/POSIX disallowed filename characters (forward slash handled cleanly first).
_INVALID_FS_CHARS_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_SLASH_WITH_SPACES_RE = re.compile(r"\s*/\s*")
_WHITESPACE_RE = re.compile(r"\s+")
_WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_sign_word(sign_word: str) -> str:
    """Normalize and sanitize a Bengali sign word into a safe filename stem."""
    text = unicodedata.normalize("NFC", sign_word or "").strip()
    if not text:
        return ""
    text = _SLASH_WITH_SPACES_RE.sub("_", text)
    text = _INVALID_FS_CHARS_RE.sub("_", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    text = text.rstrip(". ")
    if text.upper() in _WINDOWS_RESERVED_NAMES:
        text = f"{text}_sign"
    return text


def is_verified_abdulla_actor(actor_entry: dict[str, Any]) -> tuple[bool, str]:
    """Validate that an actor entry strictly belongs to Abdulla.

    Returns (is_valid, reason). Flags any inconsistency across actorName,
    actorPrefix, and videoFile prefix rather than trusting a single field blindly.
    """
    actor_name = str(actor_entry.get("actorName") or "").strip()
    actor_prefix = str(actor_entry.get("actorPrefix") or "").strip().lower()
    video_file = str(actor_entry.get("videoFile") or "").strip()

    matches_name = actor_name.lower() == config.TARGET_ACTOR_NAME.lower()
    matches_prefix = actor_prefix == config.TARGET_ACTOR_PREFIX
    matches_filename = video_file.lower().startswith(f"{config.TARGET_ACTOR_PREFIX}_")

    if not (matches_name or matches_prefix or matches_filename):
        return False, "not_abdulla"

    if not (matches_name and matches_prefix and matches_filename):
        return (
            False,
            f"inconsistent_actor_fields(name={actor_name!r}, prefix={actor_prefix!r}, file={video_file!r})",
        )

    if not actor_entry.get("videoExists", False):
        return False, "video_not_available"

    return True, "verified"


def _verify_inconsistent_record(
    word_id: str,
    actor_entry: dict[str, Any],
    session: Any,
) -> bool:
    """Cross-check an inconsistent record against Parquet and /api/motion-meta."""
    parquet_file = str(actor_entry.get("parquetFile") or "").strip()
    if parquet_file and actor_entry.get("parquetExists"):
        pq = discover.fetch_parquet_identity(word_id, parquet_file, session=session)
        if pq and pq["actor"].strip().lower() == config.TARGET_ACTOR_NAME.lower():
            return True
    prefix = str(actor_entry.get("actorPrefix") or "").strip().lower()
    if prefix:
        mm = discover.fetch_motion_meta(word_id, prefix, session=session)
        if mm and str(mm.get("actorName") or "").strip().lower() == config.TARGET_ACTOR_NAME.lower():
            return True
    return False


def build_abdulla_metadata(
    master_words: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Extract verified Abdulla records and assign collision-free Bengali filenames."""
    raw_records: list[dict[str, Any]] = []
    flagged_records: list[dict[str, Any]] = []
    missing_abdulla_words: list[str] = []

    verify_session = config.create_http_session()
    try:
        for word in master_words:
            word_id = str(word.get("wordId") or "").strip()
            bangla_word = str(word.get("banglaWord") or "").strip()
            english_word = str(word.get("englishWord") or "").strip()
            category = str(word.get("category") or "").strip()
            category_english = str(word.get("categoryEnglish") or "").strip()

            found_ab_for_word = False
            for actor_entry in word.get("actors", []):
                is_valid, reason = is_verified_abdulla_actor(actor_entry)
                if reason == "not_abdulla":
                    continue

                found_ab_for_word = True
                if not is_valid:
                    if reason.startswith("inconsistent_actor_fields") and actor_entry.get("videoExists"):
                        logger.warning("Flagged inconsistent record word_id=%s: %s", word_id, reason)
                        if not _verify_inconsistent_record(word_id, actor_entry, verify_session):
                            flagged_records.append({"word_id": word_id, "reason": reason})
                            continue
                    else:
                        flagged_records.append({"word_id": word_id, "reason": reason})
                        continue

                video_filename = str(actor_entry.get("videoFile") or "").strip()
                parquet_filename = str(actor_entry.get("parquetFile") or "").strip()
                if not video_filename:
                    flagged_records.append({"word_id": word_id, "reason": "empty_video_filename"})
                    continue

                stem = sanitize_sign_word(bangla_word)
                missing_meta = not bool(stem)

                raw_records.append(
                    {
                        "word_id": word_id,
                        "sign_word": bangla_word,
                        "english_word": english_word,
                        "category": category,
                        "category_english": category_english,
                        "actor": str(actor_entry.get("actorName") or "").strip(),
                        "actor_prefix": str(actor_entry.get("actorPrefix") or "").strip().lower(),
                        "video_filename": video_filename,
                        "parquet_filename": parquet_filename,
                        "video_exists": bool(actor_entry.get("videoExists")),
                        "parquet_exists": bool(actor_entry.get("parquetExists")),
                        "video_url": config.VIDEO_URL_TEMPLATE.format(
                            word_id=word_id, video_filename=video_filename
                        ),
                        "parquet_url": config.PARQUET_URL_TEMPLATE.format(
                            word_id=word_id, parquet_filename=parquet_filename
                        )
                        if parquet_filename
                        else "",
                        "_stem": stem,
                        "missing_metadata": missing_meta,
                    }
                )

            if not found_ab_for_word:
                missing_abdulla_words.append(word_id)
    finally:
        verify_session.close()

    # Count sanitized non-empty stems case-insensitively (NTFS is case-insensitive).
    stem_counts = Counter(
        rec["_stem"].lower() for rec in raw_records if rec["_stem"]
    )
    duplicate_stems = {stem for stem, cnt in stem_counts.items() if cnt > 1}

    assigned_lower_names: set[str] = set()
    final_records: list[dict[str, Any]] = []
    duplicate_word_records = 0

    for rec in raw_records:
        stem = rec.pop("_stem")
        is_dup = False
        if not stem:
            local_filename = f"missing_word_{rec['word_id']}.mp4"
        elif stem.lower() in duplicate_stems:
            is_dup = True
            duplicate_word_records += 1
            local_filename = f"{stem}_{rec['word_id']}.mp4"
        else:
            local_filename = f"{stem}.mp4"

        # Final collision guard in case an explicit suffix collides with another stem.
        if local_filename.lower() in assigned_lower_names:
            is_dup = True
            base = local_filename[:-4]
            local_filename = f"{base}_{rec['word_id']}.mp4"

        assigned_lower_names.add(local_filename.lower())
        rec["local_filename"] = local_filename
        rec["is_duplicate_word"] = is_dup
        final_records.append(rec)

    stats = {
        "total_master_words": len(master_words),
        "total_abdulla_recordings": len(final_records),
        "words_without_abdulla": len(missing_abdulla_words),
        "flagged_inconsistent_or_unavailable": len(flagged_records),
        "missing_metadata_count": sum(1 for r in final_records if r["missing_metadata"]),
        "duplicate_bengali_word_groups": len(duplicate_stems),
        "duplicate_bengali_word_records": duplicate_word_records,
        "flagged_details": flagged_records,
    }
    return final_records, stats


def save_abdulla_metadata(records: list[dict[str, Any]]) -> None:
    """Persist Abdulla-only metadata to CSV and JSON in data/."""
    config.ensure_directories()
    df = pd.DataFrame(records)
    df.to_csv(config.ABDULLA_METADATA_CSV, index=False, encoding="utf-8-sig")
    config.ABDULLA_METADATA_JSON.write_text(
        json.dumps(records, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info(
        "Saved %d verified Abdulla records to %s and %s",
        len(records),
        config.ABDULLA_METADATA_CSV,
        config.ABDULLA_METADATA_JSON,
    )
