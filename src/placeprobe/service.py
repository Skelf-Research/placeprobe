"""Glue between storage, the model and the database."""

from __future__ import annotations

import logging
from datetime import timedelta

import httpx
from sqlalchemy import select

from .analyzer import AnalysisError, ChatClient, analyze_image
from .config import Settings
from .db import Analysis, Database, utcnow
from .storage import ImageStore
from .websearch import find_web_matches

log = logging.getLogger(__name__)


class Service:
    def __init__(
        self,
        settings: Settings,
        client: ChatClient | None = None,
        http_client: httpx.Client | None = None,
    ):
        self.settings = settings
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        self.store = ImageStore(settings.images_dir, settings.max_image_side)
        self.db = Database(settings.database_url)
        self.client = client
        self.http_client = http_client

    def analyze(self, data: bytes, hint: str | None = None) -> Analysis:
        """Store a sanitised copy of the image, run the model, and record the result.

        Raises storage.InvalidImageError if the upload is not an image.
        """
        self.purge_expired()
        stored = self.store.save(data)
        hint = (hint or "").strip()[:500] or None
        analysis = Analysis(
            id=stored.image_id, status="running", hint=hint, model=self.settings.model
        )
        with self.db.session() as s:
            s.add(analysis)
            s.commit()

        try:
            result = analyze_image(
                stored.path.read_bytes(), self.settings, hint=hint, client=self.client
            )
            result.web_matches = find_web_matches(
                stored.image_id, self.settings, client=self.http_client
            )
            analysis.result_json = result.model_dump_json()
            analysis.status = "completed"
        except AnalysisError as exc:
            log.warning("Analysis %s failed: %s", analysis.id, exc)
            analysis.status = "failed"
            analysis.error = str(exc)
        except Exception:
            log.exception("Unexpected error during analysis %s", analysis.id)
            analysis.status = "failed"
            analysis.error = "Unexpected error during analysis"

        if self.settings.retention_hours <= 0:
            self.store.delete(analysis.id)
            analysis.image_deleted_at = utcnow()

        with self.db.session() as s:
            s.merge(analysis)
            s.commit()
        return analysis

    def delete(self, analysis_id: str) -> bool:
        with self.db.session() as s:
            analysis = s.get(Analysis, analysis_id)
            if analysis is None:
                return False
            self.store.delete(analysis.id)
            s.delete(analysis)
            s.commit()
        return True

    def purge_expired(self) -> int:
        """Delete stored images older than the retention window. Results are kept."""
        if self.settings.retention_hours <= 0:
            cutoff = utcnow()
        else:
            cutoff = utcnow() - timedelta(hours=self.settings.retention_hours)
        count = 0
        with self.db.session() as s:
            stmt = select(Analysis).where(
                Analysis.image_deleted_at.is_(None),
                Analysis.created_at < cutoff,
                # leave in-flight requests alone unless they are clearly stuck
                (Analysis.status != "running")
                | (Analysis.created_at < utcnow() - timedelta(hours=1)),
            )
            for analysis in s.scalars(stmt):
                self.store.delete(analysis.id)
                analysis.image_deleted_at = utcnow()
                count += 1
            s.commit()
        return count
