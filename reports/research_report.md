# Ishaara AI – Reverse Engineering & Data Architecture Research Report

## 1. Investigation Summary

We investigated `https://ishaara.ai/repository` and its detail pages (`/repository/[wordId]`) by inspecting the rendered HTML, Next.js client bundles, live API endpoints, Parquet landmark files, and video asset headers.

All repository metadata and media assets are **publicly accessible without authentication, cookies, or CAPTCHA gates**.

---

## 2. Master Index Endpoint & Pagination

- **Master Index Endpoint:** `GET https://ishaara.ai/api/words`
- **Discovery Source:** Found directly in Next.js bundle `/_next/static/chunks/app/repository/page-230d9e20f237eef7.js`:
  ```js
  fetch("/api/words").then(e => e.json())
  ```
- **Response Format:** `application/json` (single payload, ~4.19 MB)
- **Pagination Mechanism:** **None at the API level.** The `/api/words` endpoint returns the entire vocabulary list in one JSON array. All category filtering, search, and pagination in `/repository` are performed client-side in React state.
- **Total Vocabulary Words Found:** **4,050** (with numeric `wordId` values ranging from `1` to `4799`).

---

## 3. Metadata Schema (`/api/words`)

Each element in the JSON array returned by `/api/words` has the following schema:

| Field | Type | Description |
|---|---|---|
| `wordId` | `string` | Unique numeric sign identifier (e.g., `"1"`, `"128"`) |
| `banglaWord` | `string` | Bengali sign word (e.g., `"বিশেষ"`, `"দুপুর"`) |
| `englishWord` | `string` | English gloss/translation (e.g., `"special"`, `"Noon"`) |
| `category` | `string` | Bengali category name |
| `categoryEnglish` | `string` | English category name |
| `hasAvailableAssets` | `boolean` | Whether sign assets exist (`true` for all 4,050 words) |
| `actors` | `array<object>` | List of signer recordings available for this word |

Each object inside `actors` has:

| Field | Type | Example |
|---|---|---|
| `actorPrefix` | `string` | `"ab"`, `"ar"`, `"la"`, `"ra"`, `"sr"` |
| `actorName` | `string` | `"Abdulla"`, `"Ariful"`, `"Lata"`, `"Rafi"`, `"Sriti"` |
| `videoFile` | `string` | `"ab_A3_ISO_100000063.mp4"` or `"ab_A3_ISO_100000047.MP4"` |
| `parquetFile` | `string` | `"ab_A3_ISO_100000063.parquet"` |
| `videoExists` | `boolean` | `true` |
| `parquetExists` | `boolean` | `true` |

---

## 4. Signer Breakdown & Abdulla Coverage

Inspection of all 4,050 entries in `/api/words`:

| Actor Prefix | Actor Name | Recordings Present | `videoExists == true` |
|---|---|---|---|
| `ab` | `Abdulla` | **4,050** | **4,050** |
| `ar` | `Ariful` | 4,049 | 4,049 |
| `la` | `Lata` | 4,050 | 4,050 |
| `ra` | `Rafi` | 4,050 | 4,050 |
| `sr` | `Sriti` | 4,050 | 4,050 |

- **Total Abdulla recordings found:** **4,050** (100% of the 4,050 vocabulary words have an Abdulla entry with `actorPrefix == "ab"`, `actorName == "Abdulla"`, `videoFile` beginning with `ab_`, `videoExists == true`, and `parquetExists == true`).
- **Actor Identification Consistency:** Zero inconsistencies were found across all 4,050 Abdulla entries in `/api/words`. Cross-verification of a random 10-word sample (plus edge-case records) against both the Parquet files and `/api/motion-meta` confirmed 100% agreement on `actor` (`"Abdulla"`), `sign_word`, and `video_filename`.

---

## 5. Asset URL Construction & Related Endpoints

Discovered in `/_next/static/chunks/app/repository/%5BwordId%5D/page-84a1ae0ece45844e.js`:

1. **Video URL:**
   `https://ishaara.ai/data/video/{wordId}/{videoFile}`
   - Important: `videoFile` extensions are case-sensitive on Nginx (`2,076` use lowercase `.mp4` and `1,974` use uppercase `.MP4`). The exact `videoFile` string from `/api/words` must be used when constructing the download URL.
   - Server supports HTTP `HEAD` and `Range` requests (`Accept-Ranges: bytes`, returning `206 Partial Content`), enabling resumable downloads.
   - Example response headers: `Server: nginx/1.27.5`, `Content-Type: video/mp4`, ISO BMFF MP4 magic bytes (`ftypisom`).

2. **Parquet Landmark & Metadata URL:**
   `https://ishaara.ai/data/parquet/{wordId}/{parquetFile}`
   - Parquet columns verified: `word_id`, `sign_word`, `actor`, `video_filename`, `frame_id`, `frame_rate`, `lh_x`, `lh_y`, `lh_z`, `rh_x`, `rh_y`, `rh_z`, `pose_x`, `pose_y`, `pose_z`, `face_x`, `face_y`, `face_z`.

3. **Motion Metadata API:**
   `GET https://ishaara.ai/api/motion-meta?wordId={wordId}&actor={actorPrefix}`
   - Returns JSON including `wordId`, `actorPrefix`, `actorName`, `nFrames`, `fps`, `durationS`, handedness, and motion descriptors.

4. **Source Maps:**
   - Public `.js.map` source maps return `404`.

---

## 6. Discovered Edge Cases & Filename Considerations

1. **Empty `banglaWord` metadata (2 records):**
   - `wordId=743` (`ab_A3_ISO_100000496.mp4`) and `wordId=3010` (`ab_A3_ISO_100000945.mp4`) have empty `banglaWord` (`""`) and empty `englishWord` (`""`) in `/api/words`, as well as empty `sign_word` (`""`) in their Parquet files.
   - Both have valid Abdulla MP4 videos (`984,958` bytes and `941,858` bytes respectively) and `motion-meta` confirming `actorName: "Abdulla"`.
   - These are flagged under `missing_metadata` and assigned safe fallback filenames (`missing_word_743.mp4` and `missing_word_3010.mp4`).

2. **Forward slashes `/` in `banglaWord` (17 records):**
   - Words such as `খ্যাতি/বিখ্যাত` (`wordId=912`) and `ক্ষেত/ ফসল জমি` (`wordId=1962`) contain `/`, which is not a valid filename character on Windows or POSIX filesystems.
   - Sanitizing `/` (and surrounding spaces) to `_` preserves Bengali Unicode readability while producing valid filenames (`খ্যাতি_বিখ্যাত.mp4`, `ক্ষেত_ফসল জমি.mp4`) with zero collisions across the 4,048 non-empty words.

3. **Duplicate `banglaWord` values:**
   - All 4,048 non-empty Bengali words are unique even after whitespace stripping, Unicode NFC normalization, and `/` sanitization. Only the 2 empty-word entries (`""`) collide on raw string value and are separated by their `wordId` (`missing_word_743.mp4`, `missing_word_3010.mp4`).

4. **TLS Certificate Chain Note:**
   - `ishaara.ai` serves a Sectigo DV certificate whose intermediate CA is resolved via Windows AIA/system store (`truststore`) rather than Python's default `certifi` bundle. Using `truststore.inject_into_ssl()` allows full TLS verification without disabling certificate validation.
