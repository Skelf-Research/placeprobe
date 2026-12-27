# placeprobe

[![CI](https://github.com/Skelf-Research/placeprobe/actions/workflows/ci.yml/badge.svg)](https://github.com/Skelf-Research/placeprobe/actions/workflows/ci.yml) [![License](https://img.shields.io/github/license/Skelf-Research/placeprobe)](LICENSE)

placeprobe is a small self-hosted web app and API that asks a vision model where a
photo was probably taken. You upload an image and get back the model's best guesses
for the location and any landmarks, the visible clues it used, a confidence score for
each guess, and a note on why it might be wrong.

It runs on your own machine with your own API key. It works with OpenAI or any
OpenAI-compatible endpoint that accepts images (for example Ollama, vLLM, LM Studio
or OpenRouter).

![Result page](docs/result.png)

*The screenshot shows the result page for a synthetic test drawing, with a canned
model reply from a local stub server. It shows the layout, not real model accuracy.*

## Read this first

- **The answers are guesses.** A language model is looking at pixels and making an
  educated guess. It is often vague, sometimes confidently wrong, and the confidence
  numbers are the model's own estimate, not a measured probability. Check anything
  that matters.
- **Do not use it to find people.** Do not use placeprobe to locate, track, or expose
  private individuals, or to work out where someone lives or is. Use it for things
  like checking where a news or stock photo was taken, sorting your own old photos, or
  learning how geolocation from visual clues works. The prompt tells the model not to
  identify people, but that is not a guarantee.
- **Images leave your machine when you use a hosted model.** If you point placeprobe
  at a hosted API, each image is sent to that provider. Use a local model if that is
  a problem.

## Quick start

You need an API key for a vision model, or a local OpenAI-compatible server.

### With uv

```bash
git clone https://github.com/Skelf-Research/placeprobe.git
cd placeprobe
cp .env.example .env        # then set OPENAI_API_KEY in .env
uv run placeprobe serve     # http://127.0.0.1:8000
```

Analyse one file from the command line and print JSON:

```bash
uv run placeprobe analyze path/to/photo.jpg --hint "taken in 2019"
```

### With Docker

```bash
cp .env.example .env        # then set OPENAI_API_KEY in .env
docker compose up --build   # http://127.0.0.1:8000
```

Data is kept in the `placeprobe-data` volume. The port is bound to `127.0.0.1` only.
If you expose it to other machines, set `PLACEPROBE_API_TOKEN` first.

### Using a local model

```bash
OPENAI_BASE_URL=http://localhost:11434/v1 PLACEPROBE_MODEL=llava uv run placeprobe serve
```

Small local models are much worse at this task than large hosted ones.

## Configuration

Set these as environment variables or in `.env`.

| Variable | Default | What it does |
|---|---|---|
| `OPENAI_API_KEY` | none | API key for the model provider. |
| `OPENAI_BASE_URL` | OpenAI | Base URL of any OpenAI-compatible API. |
| `PLACEPROBE_MODEL` | `gpt-4o` | Model name. It must accept image input. |
| `PLACEPROBE_REQUEST_TIMEOUT` | `120` | Seconds to wait for the model. |
| `PLACEPROBE_DATA_DIR` | `./data` | Where the SQLite database and images are stored. |
| `PLACEPROBE_RETENTION_HOURS` | `24` | How long uploaded images are kept. `0` deletes each image as soon as its analysis finishes. Text results are kept until you delete them. |
| `PLACEPROBE_MAX_UPLOAD_MB` | `15` | Largest accepted upload. |
| `PLACEPROBE_MAX_IMAGE_SIDE` | `2048` | Images are downscaled so their longest side is at most this many pixels. |
| `PLACEPROBE_API_TOKEN` | none | If set, the UI and API require this token. |
| `SERPAPI_API_KEY` | none | Enables reverse image search (see below). |
| `PLACEPROBE_PUBLIC_BASE_URL` | none | Public URL of this instance. Required for reverse image search. |

## API

Interactive docs are at `/docs` when the server is running.

```bash
# analyse an image (waits for the model, usually 10-60 seconds)
curl -F image=@photo.jpg -F hint="somewhere in Portugal" http://127.0.0.1:8000/api/analyses

# list, fetch, delete
curl http://127.0.0.1:8000/api/analyses
# Fetch the third page of 50 analyses, newest first.
curl 'http://127.0.0.1:8000/api/analyses?limit=50&offset=100'
curl http://127.0.0.1:8000/api/analyses/<id>
curl -X DELETE http://127.0.0.1:8000/api/analyses/<id>
```

If `PLACEPROBE_API_TOKEN` is set, add `-H "Authorization: Bearer <token>"`.

A successful analysis returns `201` with a `result` object containing `summary`,
`locations`, `landmarks`, `clues`, `time_of_day`, `season`, `caveats` and
`web_matches`. Each location and landmark has `name`, `confidence` (0 to 1),
`reasoning`, and `lat`/`lng` when the model tied it to a specific place. If the model
call fails or returns something unusable, the API returns `502` with `status: failed`
and an `error` message.

### Summarize saved analyses offline

The API list response is a JSON array. You can count analyses and suggestions locally
with `jq`; this reads only the file you name and does not call a model or any network
service. The fixtures in `docs/examples/` contain synthetic data only.

```bash
jq -e '
  if type != "array" then error("expected an array of analyses")
  elif any(.[]; (.result | type) != "object"
      or (.result.locations | type) != "array"
      or (.result.landmarks | type) != "array")
    then error("each analysis must have locations and landmarks arrays")
  else
    {
      analyses: length,
      location_suggestions: ([.[].result.locations[]] | length),
      landmark_suggestions: ([.[].result.landmarks[]] | length),
      analyses_without_locations: ([.[] | select(.result.locations | length == 0)] | length)
    }
  end
' docs/examples/analyses.json
```

Expected output:

```json
{
  "analyses": 2,
  "location_suggestions": 2,
  "landmark_suggestions": 1,
  "analyses_without_locations": 1
}
```

An empty array is valid and reports zero counts. Malformed results and non-array
`locations` or `landmarks` values fail with a generic error; the command does not
print the input records. This example was checked with jq 1.7.1.

## How it works

1. The upload is decoded with Pillow and re-encoded as a plain JPEG. This drops all
   EXIF, GPS, XMP and other metadata, so neither the stored file nor the model sees
   the camera's location data. The image is also downscaled.
2. The cleaned image is sent to the model with a prompt that asks it to reason from
   visible clues (signs, language, architecture, road markings, vegetation, landmarks),
   to prefer a broad correct answer over a precise unsupported one, to give calibrated
   confidence, not to identify people, and not to invent URLs.
3. The reply is parsed as JSON and normalised: confidences are clamped to 0..1 and
   coordinates outside valid ranges are dropped.
4. The result is stored in SQLite. The image is deleted when the retention window
   passes (checked on each new upload) or immediately if retention is `0`.

The model is never asked for web sources, because models make up plausible-looking
URLs. Web matches only come from a real search provider:

### Optional reverse image search

If `SERPAPI_API_KEY` and `PLACEPROBE_PUBLIC_BASE_URL` are both set, placeprobe also
asks [SerpApi](https://serpapi.com/)'s Google Lens engine for visually similar images
on the web. Google Lens has to fetch the image by URL, so this only works if your
instance is reachable from the internet. In that mode `/images/<id>.jpg` is served
without the token; the id is 128 random bits and the file is removed when retention
expires. SerpApi is a paid third-party service with its own terms.

## Limits

- Accuracy depends almost entirely on the model. Indoor shots, generic landscapes,
  close-ups and heavily cropped images usually get country-level guesses at best.
- The model can be confidently wrong, and can be misled by the hint you give it.
- Analysis is synchronous: one request waits for one model call.
- It is built for one person or a small trusted group. There are no user accounts,
  only an optional shared token. Do not put it on the public internet without one.
- The result page loads Leaflet from unpkg and map tiles from OpenStreetMap when the
  model returns coordinates.

## Development

```bash
uv sync
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

Tests use a fake model client, so no API key is needed.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).
Report security problems privately as described in [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
