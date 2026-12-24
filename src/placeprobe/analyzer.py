"""Ask a vision model for a location guess and normalise its answer."""

from __future__ import annotations

import base64
import json
import math
import re
from typing import Any, Protocol

from pydantic import BaseModel, Field, ValidationError, field_validator

from .config import Settings

PROMPT = """You are helping someone work out where a photo was taken.
Look only at what is visible in the image. Use clues such as signs and their language,
architecture, road markings, vegetation, terrain, vehicles, and landmarks.

Rules:
- Give your best guesses, most likely first. Prefer a broad but correct answer
  (country or region) over a precise but unsupported one.
- Give coordinates only when you can tie them to a specific identifiable place.
- Confidence is a number from 0 to 1. Be calibrated: most photos without a clear
  landmark or readable sign should not get more than 0.5.
- Do not identify, describe or guess the identity of any person in the image.
- Do not invent web pages, URLs or sources.

Reply with a single JSON object and nothing else, using this shape:
{
  "summary": "two or three sentences on what the image shows and your overall guess",
  "locations": [
    {"name": "place name", "country": "country or null", "lat": number or null,
     "lng": number or null, "confidence": 0.0, "reasoning": "which clues support this"}
  ],
  "landmarks": [
    {"name": "landmark name", "lat": number or null, "lng": number or null,
     "confidence": 0.0, "reasoning": "why you think this is the landmark"}
  ],
  "clues": ["short description of each visible clue you used"],
  "time_of_day": "e.g. morning, midday, dusk, night, or null",
  "season": "e.g. winter, or null",
  "caveats": "what could make this guess wrong"
}"""


class Place(BaseModel):
    name: str
    country: str | None = None
    lat: float | None = None
    lng: float | None = None
    confidence: float = 0.0
    reasoning: str | None = None

    @field_validator("name", "country", "reasoning", mode="before")
    @classmethod
    def _text(cls, v: Any) -> str | None:
        return str(v) if v is not None else None

    @field_validator("confidence", mode="before")
    @classmethod
    def _confidence(cls, v: Any) -> float:
        try:
            v = float(v)
        except (TypeError, ValueError):
            return 0.0
        if not math.isfinite(v):
            return 0.0
        if v > 1:  # some models answer in percent
            v = v / 100
        return max(0.0, min(1.0, v))

    @field_validator("lat", "lng", mode="before")
    @classmethod
    def _coord(cls, v: Any) -> float | None:
        try:
            return float(v) if v is not None else None
        except (TypeError, ValueError):
            return None

    def model_post_init(self, __context: Any) -> None:
        if (
            self.lat is None
            or self.lng is None
            or not (-90 <= self.lat <= 90 and -180 <= self.lng <= 180)
        ):
            self.lat = None
            self.lng = None


class WebMatch(BaseModel):
    title: str | None = None
    url: str
    source: str | None = None


class AnalysisResult(BaseModel):
    summary: str = ""
    locations: list[Place] = Field(default_factory=list)
    landmarks: list[Place] = Field(default_factory=list)
    clues: list[str] = Field(default_factory=list)
    time_of_day: str | None = None
    season: str | None = None
    caveats: str | None = None
    web_matches: list[WebMatch] = Field(default_factory=list)

    @field_validator("summary", mode="before")
    @classmethod
    def _summary(cls, v: Any) -> str:
        return str(v) if v is not None else ""

    @field_validator("caveats", mode="before")
    @classmethod
    def _caveats(cls, v: Any) -> str | None:
        if isinstance(v, list):
            return "; ".join(str(item) for item in v if item is not None)
        return str(v) if v is not None else None

    @field_validator("locations", "landmarks", mode="before")
    @classmethod
    def _places(cls, v: Any) -> list[Any]:
        if not isinstance(v, list):
            return []
        return [p for p in v if isinstance(p, dict) and p.get("name")]

    @field_validator("clues", mode="before")
    @classmethod
    def _clues(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            return [v] if v else []
        if not isinstance(v, list):
            return []
        return [str(c) for c in v if c]


class ChatClient(Protocol):
    """The subset of the OpenAI client we use. Tests pass a fake."""

    chat: Any


class AnalysisError(RuntimeError):
    pass


def make_client(settings: Settings) -> ChatClient:
    if not settings.openai_api_key and not settings.openai_base_url:
        raise AnalysisError(
            "No model configured. Set OPENAI_API_KEY (and OPENAI_BASE_URL for "
            "other OpenAI-compatible providers)."
        )
    from openai import OpenAI

    return OpenAI(
        api_key=settings.openai_api_key or "not-needed",
        base_url=settings.openai_base_url,
        timeout=settings.request_timeout,
    )


def extract_json(text: str) -> dict[str, Any]:
    """Parse the model reply, tolerating code fences or text around the object."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise AnalysisError("Model reply did not contain JSON") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise AnalysisError("Model reply was not valid JSON") from exc
    if not isinstance(data, dict):
        raise AnalysisError("Model reply was not a JSON object")
    return data


def analyze_image(
    image_jpeg: bytes,
    settings: Settings,
    hint: str | None = None,
    client: ChatClient | None = None,
) -> AnalysisResult:
    client = client or make_client(settings)
    data_url = "data:image/jpeg;base64," + base64.b64encode(image_jpeg).decode()
    text = PROMPT
    if hint:
        text += f"\n\nContext from the user (may be wrong): {hint.strip()[:500]}"
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": text},
                {"type": "image_url", "image_url": {"url": data_url, "detail": "high"}},
            ],
        }
    ]
    kwargs: dict[str, Any] = {"model": settings.model, "messages": messages, "max_tokens": 2000}
    try:
        response = client.chat.completions.create(response_format={"type": "json_object"}, **kwargs)
    except Exception as exc:
        # Some OpenAI-compatible servers reject response_format; retry without it.
        if getattr(exc, "status_code", None) not in (400, 422):
            raise AnalysisError(f"Model request failed: {exc}") from exc
        try:
            response = client.chat.completions.create(**kwargs)
        except Exception as exc2:
            raise AnalysisError(f"Model request failed: {exc2}") from exc2

    choices = getattr(response, "choices", None)
    if not isinstance(choices, list) or not choices:
        raise AnalysisError("Model returned no choices")
    message = getattr(choices[0], "message", None)
    content = getattr(message, "content", None)
    if not isinstance(content, str) or not content.strip():
        raise AnalysisError("Model returned no text message")
    data = extract_json(content)
    data.pop("web_matches", None)  # only filled from a real search provider
    try:
        return AnalysisResult.model_validate(data)
    except ValidationError as exc:
        raise AnalysisError(f"Model reply did not match the expected shape: {exc}") from exc
