# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Log SerpApi errors returned in successful HTTP responses and redact request credentials and image URLs (#22).

### Added

- Self-hosted web app and API that asks a vision model where a photo was probably taken, with locations, landmarks, visible clues, confidence and caveats.
- Uploads are re-encoded to strip EXIF, GPS and other metadata before storage or model calls.
- Works with OpenAI or any OpenAI-compatible endpoint that accepts images, including local models.
- Optional reverse image search through SerpApi Google Lens.
- Optional API token, configurable image retention and SQLite storage.
- Download one analysis as JSON or GeoJSON from the result page.
- Configured image size limit is checked before the form is submitted.
- `GET /api/analyses` accepts an `offset` parameter for paging (#21).
- `placeprobe --version` prints the installed version (#24).

### Fixed

- Transparent palette PNGs are flattened onto white, like other transparent images, instead of black (#17).

### Fixed

- Reject non-positive image size, upload limit and request timeout settings at startup (#19).

### Fixed

- Null summaries, list-shaped caveats, single clue strings and numeric place text are normalized instead of failing the analysis (#15).
- NaN and infinite model confidences are shown as 0%, not 100% (#14).

### Fixed

- An empty or unexpected model response marks the analysis as failed instead of leaving it stuck as running (#16).

### Fixed

- Scale high-bit-depth greyscale images to 8 bits to preserve tonal detail (#18).

[Unreleased]: https://github.com/Skelf-Research/placeprobe/commits/main
