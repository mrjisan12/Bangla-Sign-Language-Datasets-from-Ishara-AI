# Ishaara AI – Abdulla Sign Language Dataset Validation Report

**Overall Validation Status:** PASSED

## 1. Final Dataset Summary

| Metric | Value |
|---|---|
| Total vocabulary words (`/api/words`) | 4,050 |
| Total Abdulla recordings in metadata | 4,050 |
| Total successfully downloaded & verified videos | 4,050 |
| Total failed downloads | 0 |
| Total missing recordings (not on disk) | 0 |
| Total dataset size | 40.7813 GB (43,788,631,867 bytes) |

## 2. Integrity & Signer Isolation Checks

| Check | Count | Status |
|---|---|---|
| Unexpected / unmapped files in output directory | 0 | PASS |
| Other-signer prefixed files (`la_`, `ar_`, `ra_`, `sr_`) | 0 | PASS |
| Mapped non-Abdulla records | 0 | PASS |
| Zero-byte files | 0 | PASS |
| Non-MP4 / HTML / corrupt header files | 0 | PASS |
| Leftover `.part` temporary files | 0 | PASS |

## 3. Metadata Notes (Empty & Duplicate Bengali Words)

- **Records with empty `sign_word` in upstream metadata:** 2
- **Duplicate Bengali word records disambiguated with `_{word_id}`:** 0

### Records with Empty `sign_word` Upstream

These records are verified Abdulla videos (`actor == "Abdulla"`, `actor_prefix == "ab"`) whose `banglaWord` / Parquet `sign_word` is empty upstream. They were saved under safe fallback names:

| `word_id` | `video_filename` | Saved As |
|---|---|---|
| 743 | `ab_A3_ISO_100000496.mp4` | `missing_word_743.mp4` |
| 3010 | `ab_A3_ISO_100000945.mp4` | `missing_word_3010.mp4` |
