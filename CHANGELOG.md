# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Security

- Reverse image search results are kept only when their link is an absolute `http`/`https` URL, and the result page renders any other stored URL as plain text instead of a link.

### Added

- Self-hosted web app and API that asks a vision model where a photo was probably taken, with locations, landmarks, visible clues, confidence and caveats.
- Uploads are re-encoded to strip EXIF, GPS and other metadata before storage or model calls.
- Works with OpenAI or any OpenAI-compatible endpoint that accepts images, including local models.
- Optional reverse image search through SerpApi Google Lens.
- Optional API token, configurable image retention and SQLite storage.
- Download one analysis as JSON or GeoJSON from the result page.
- Configured image size limit is checked before the form is submitted.

[Unreleased]: https://github.com/Skelf-Research/placeprobe/commits/main
