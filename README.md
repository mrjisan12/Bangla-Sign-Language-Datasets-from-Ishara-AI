# Ishaara AI – Bangla Sign Language Dataset Downloader

Downloads, verifies, and validates publicly available Bangla Sign Language (BSL) videos from [ishaara.ai/repository](https://ishaara.ai/repository).

By default, this codebase is configured to download every video belonging exclusively to the signer **Abdulla** (`actorPrefix = "ab"`), saving each file under its sanitized Bengali sign word filename inside `Abdulla_Sign_Language_Dataset/`.

---

## Features

- **Full API Discovery & Cross-Verification:** Fetches the complete `/api/words` vocabulary index (`4,050` words) and cross-checks inconsistent entries against `/api/motion-meta` and Parquet landmark files.
- **Strict Signer Isolation:** Enforces an exact 3-way match (`actorName`, `actorPrefix`, and `videoFile` prefix) during metadata extraction, download, and post-download validation.
- **Bengali Filename Sanitization:** Normalizes Bengali Unicode (`NFC`), replaces invalid filesystem characters (such as `/`), handles missing upstream `banglaWord` values (`missing_word_{word_id}.mp4`), and disambiguates duplicate stems using `_{word_id}`.
- **Resumable Multi-Threaded Downloads:** Uses HTTP `Range` (`206 Partial Content`) via `data/.parts/`, automatic `HTTP 429` `Retry-After` / exponential backoff, atomic file replacement, and a single-instance file lock (`data/.downloader.lock`).
- **MP4 Integrity & TLS Verification:** Validates ISO BMFF MP4 headers (`ftyp`) to reject HTML/JSON error payloads and injects the OS trust store via `truststore` so `ishaara.ai`'s Sectigo certificate chain verifies cleanly.

---

## Available Signers (Ishaara AI Repository)

There are **5 signers** in the Ishaara AI dataset. Currently, the downloader is set to **Abdulla (`ab`)**.

| `actorPrefix` | `actorName` | Recordings in `/api/words` | Current Status |
|---|---|---|---|
| `ab` | `Abdulla` | 4,050 | **Active (Default)** |
| `la` | `Lata` | 4,050 | Supported (update config) |
| `ar` | `Ariful` | 4,049 | Supported (update config) |
| `sr` | `Sriti` | 4,050 | Supported (update config) |
| `ra` | `Rafi` | 4,050 | Supported (update config) |

Reference config values for the other 4 signers:

```json
[
  { "actorPrefix": "la", "actorName": "Lata" },
  { "actorPrefix": "ar", "actorName": "Ariful" },
  { "actorPrefix": "sr", "actorName": "Sriti" },
  { "actorPrefix": "ra", "actorName": "Rafi" }
]
```

---

## Switching to Another Signer

If you want to download videos for **Lata**, **Ariful**, **Sriti**, or **Rafi** instead of Abdulla, update the following locations:

### 1. Required Functional Changes (`config.py`)

In [`config.py`](config.py):

- **Target actor name & prefix** (lines 34–35):
  ```python
  TARGET_ACTOR_NAME = "Abdulla"   # Change to "Lata", "Ariful", "Sriti", or "Rafi"
  TARGET_ACTOR_PREFIX = "ab"      # Change to "la", "ar", "sr", or "ra"
  ```
- **Output dataset directory** (line 15) — change this so videos from different signers stay separated:
  ```python
  DATASET_DIR = PROJECT_ROOT / "Abdulla_Sign_Language_Dataset"
  # Example for Lata:
  # DATASET_DIR = PROJECT_ROOT / "Lata_Sign_Language_Dataset"
  ```
- **Metadata output filenames** (lines 18–19, recommended):
  ```python
  ABDULLA_METADATA_CSV = DATA_DIR / "abdulla_metadata.csv"
  ABDULLA_METADATA_JSON = DATA_DIR / "abdulla_metadata.json"
  # Example: DATA_DIR / "lata_metadata.csv" and DATA_DIR / "lata_metadata.json"
  ```

### 2. Required Signer-Isolation Check (`validator.py`)

In [`validator.py`](validator.py) (line 15), `_OTHER_ACTOR_PREFIXES` lists the prefixes of the *other* four signers that must never appear in the output folder:

```python
_OTHER_ACTOR_PREFIXES = ("la_", "ar_", "ra_", "sr_")
```

When switching to another signer, swap the new target prefix out and put `"ab_"` in. For example, for **Lata (`la`)**:

```python
_OTHER_ACTOR_PREFIXES = ("ab_", "ar_", "ra_", "sr_")
```

### 3. Optional Cosmetic / Report Label Updates

All core filtering, downloading, and validation logic reads from `config.TARGET_ACTOR_NAME` and `config.TARGET_ACTOR_PREFIX`. However, a few console headings, report labels, and summary keys still contain the word `"Abdulla"` / `"abdulla"`. If you want clean signer-specific logs and reports, also update:

- [`validator.py`](validator.py) — report title and table labels (lines 115, 124, 136, 153)
- [`downloader.py`](downloader.py) — console banner/progress labels (lines 354, 356)
- [`main.py`](main.py) — CLI `--help` description (line 55)

> **Tip:** Once `data/master_metadata.json` is cached locally, you do not need to re-fetch `/api/words` when switching signers—running `python main.py` will reuse the cached index and filter for your newly configured signer.

---

## Project Structure

```text
ishaara-abdulla-downloader/
├── main.py                              # CLI orchestrator & single-instance lock
├── config.py                            # URLs, paths, target actor settings, HTTP session
├── discover.py                          # /api/words, /api/motion-meta & Parquet helpers
├── metadata.py                          # Signer verification, Bengali sanitization, deduplication
├── downloader.py                        # Resumable threaded downloader with 429 backoff
├── validator.py                         # Dataset integrity & signer isolation validator
├── requirements.txt                     # Python dependencies
├── .gitignore                           # Excludes videos, temp .part files, logs & cached data
├── README.md                            # Project documentation
├── reports/
│   ├── research_report.md               # Reverse-engineering & API schema findings
│   ├── validation_report.md             # Final dataset verification report
│   ├── download_summary.json            # Aggregate download counts & dataset size
│   ├── download_report.csv              # Per-video download status (generated)
│   ├── failed_downloads.csv             # Failed items for targeted retry (generated)
│   └── downloader.log                   # Execution log (generated)
├── data/
│   ├── master_metadata.json             # Raw /api/words index (4,050 words, generated)
│   ├── abdulla_metadata.csv             # Verified Abdulla-only metadata (generated)
│   ├── abdulla_metadata.json            # Verified Abdulla-only metadata JSON (generated)
│   └── .parts/                          # In-progress .part video chunks (temporary)
└── Abdulla_Sign_Language_Dataset/       # Downloaded Bengali-named MP4 files (gitignored)
```

---

## Installation

Python 3.10+ is recommended.

```bash
pip install -r requirements.txt
```

Dependencies (`requirements.txt`):
- `requests>=2.31.0`
- `pandas>=2.0.0`
- `pyarrow>=15.0.0`
- `truststore>=0.10.0`

---

## Usage

Run discovery only (fetches `/api/words` if not cached and builds `data/abdulla_metadata.*`):

```bash
python main.py --discover-only
```

Force refresh `/api/words` from the server:

```bash
python main.py --discover-only --refresh-metadata
```

Download all verified videos and run post-download validation (default `5` workers):

```bash
python main.py --workers 5
```

Smoke-test with a small subset or bounded batch of pending videos:

```bash
python main.py --limit 10
python main.py --pending-limit 100
```

Retry only failed downloads listed in `reports/failed_downloads.csv`:

```bash
python main.py --retry-failed
```

Run validation only and regenerate `reports/validation_report.md`:

```bash
python main.py --validate-only
```

---

## Verified Dataset Snapshot (Abdulla)

From [reports/validation_report.md](reports/validation_report.md) and [reports/download_summary.json](reports/download_summary.json):

- **Total vocabulary words (`/api/words`):** `4,050`
- **Verified Abdulla videos downloaded & validated:** `4,050 / 4,050` (`0` failed, `0` missing)
- **Total dataset size:** `40.7813 GB` (`43,788,631,867` bytes)
- **Validation status:** `PASSED`

For full API reverse-engineering details, see [reports/research_report.md](reports/research_report.md).
