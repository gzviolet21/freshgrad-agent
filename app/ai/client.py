from __future__ import annotations

import hashlib
import logging
import math
import re
import time
from typing import Optional, TypeVar

from pydantic import BaseModel

from app.ai.budget import DailyBudget
from app.config import Settings, get_settings

logger = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

_TOKEN_RE = re.compile(r"[a-zA-Z0-9+#.]{2,}")

try:
    import numpy as _np  # type: ignore[import-not-found]
except ImportError:
    _np = None


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b:
        return 0.0
    if len(a) != len(b):
        logger.warning("Embedding dimension mismatch: %d vs %d", len(a), len(b))
        return 0.0
    if _np is not None:
        va = _np.asarray(a, dtype=_np.float32)
        vb = _np.asarray(b, dtype=_np.float32)
        denom = float(_np.linalg.norm(va) * _np.linalg.norm(vb))
        if denom == 0.0:
            return 0.0
        return max(0.0, min(1.0, float(_np.dot(va, vb)) / denom))
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def local_hash_embedding(text: str, dims: int = 128) -> list[float]:
    """Deterministic lightweight semantic-ish fallback embedding for offline/test runs."""
    vec = [0.0] * dims
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dims
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


class AIClient:
    """Thin wrapper over google-genai with automatic offline fallback."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._client = None
        self._thinking_level_unsupported = False
        if self.settings.has_gemini:
            try:
                from google import genai  # type: ignore

                self._client = genai.Client(api_key=self.settings.gemini_api_key)
            except Exception as exc:
                logger.warning("Failed to initialize Gemini client, using local fallback: %s", exc)
                self._client = None
        # Persistent daily cap on generation calls, shared by every channel and process.
        self.budget: Optional[DailyBudget] = None
        if self._client is not None and self.settings.max_daily_gemini_calls > 0:
            self.budget = DailyBudget(
                self.settings.db_path, "gemini_generate", self.settings.max_daily_gemini_calls
            )

    def _generation_config(self, types, *, schema_cls, temperature: float,
                           thinking_level: Optional[str], timeout_s: Optional[float]):
        kwargs: dict[str, object] = {
            "response_mime_type": "application/json",
            "response_schema": schema_cls,
            "temperature": temperature,
        }
        if thinking_level and not self._thinking_level_unsupported:
            kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
        if timeout_s:
            kwargs["http_options"] = types.HttpOptions(timeout=int(timeout_s * 1000))
        return types.GenerateContentConfig(**kwargs)

    def _generate(self, contents, schema_cls: type[T], *, temperature: float,
                  thinking_level: Optional[str], timeout_s: Optional[float]):
        from google.genai import types  # type: ignore

        def call():
            return self._client.models.generate_content(
                model=self.settings.gemini_fast_model,
                contents=contents,
                config=self._generation_config(
                    types, schema_cls=schema_cls, temperature=temperature,
                    thinking_level=thinking_level, timeout_s=timeout_s,
                ),
            )

        try:
            return call()
        except Exception as exc:
            # A model that doesn't take thinking_level answers 400; drop it for the rest of the process.
            if thinking_level and not self._thinking_level_unsupported and "thinking" in str(exc).lower():
                logger.warning("Model %s rejected thinking_level=%s; retrying without it: %s",
                               self.settings.gemini_fast_model, thinking_level, exc)
                self._thinking_level_unsupported = True
                return call()
            raise

    def _generation_allowed(self) -> bool:
        return self.budget is None or self.budget.consume()

    @property
    def is_live(self) -> bool:
        return self._client is not None

    def embed(self, text: str) -> list[float]:
        cleaned = text.strip()[:8000]
        if not cleaned:
            return local_hash_embedding("")

        if self._client is not None:
            from google.genai import types  # type: ignore

            dim = self.settings.gemini_embed_dim
            embed_cfg = types.EmbedContentConfig(output_dimensionality=dim) if dim > 0 else None
            last_exc: Optional[Exception] = None
            for attempt in range(2):
                try:
                    kwargs = {"model": self.settings.gemini_embed_model, "contents": cleaned}
                    if embed_cfg is not None:
                        kwargs["config"] = embed_cfg
                    res = self._client.models.embed_content(**kwargs)
                    if res.embeddings and res.embeddings[0].values:
                        return list(res.embeddings[0].values)
                except Exception as exc:
                    last_exc = exc
                    if attempt == 0:
                        time.sleep(0.3)
            if last_exc is not None:
                logger.warning("Gemini embed failed after retry, falling back to local hash embedding: %s", last_exc)

        return local_hash_embedding(cleaned)

    def embed_batch(self, texts: list[str], batch_size: int = 50) -> list[list[float]]:
        """Batch-embed many texts in chunks to minimize Gemini API calls on large ingests."""
        if not texts:
            return []
        cleaned = [t.strip()[:8000] for t in texts]
        if self._client is None:
            return [local_hash_embedding(t) for t in cleaned]

        from google.genai import types  # type: ignore

        dim = self.settings.gemini_embed_dim
        embed_cfg = types.EmbedContentConfig(output_dimensionality=dim) if dim > 0 else None
        results: list[list[float]] = []
        size = max(1, batch_size)
        for i in range(0, len(cleaned), size):
            chunk = cleaned[i : i + size]
            non_empty_indices = [idx for idx, txt in enumerate(chunk) if txt]
            chunk_vecs: list[list[float]] = [local_hash_embedding(txt) for txt in chunk]
            if non_empty_indices:
                contents = [chunk[idx] for idx in non_empty_indices]
                last_exc: Optional[Exception] = None
                for attempt in range(2):
                    try:
                        kwargs = {"model": self.settings.gemini_embed_model, "contents": contents}
                        if embed_cfg is not None:
                            kwargs["config"] = embed_cfg
                        res = self._client.models.embed_content(**kwargs)
                        if res.embeddings and len(res.embeddings) == len(non_empty_indices):
                            for pos, emb in zip(non_empty_indices, res.embeddings):
                                if emb.values:
                                    chunk_vecs[pos] = list(emb.values)
                            last_exc = None
                            break
                    except Exception as exc:
                        last_exc = exc
                        if attempt == 0:
                            time.sleep(0.3)
                if last_exc is not None:
                    logger.warning(
                        "Gemini batch embed failed (%d items) after retry, falling back to local hash: %s",
                        len(non_empty_indices),
                        last_exc,
                    )
            results.extend(chunk_vecs)
        return results

    def generate_json(
        self,
        prompt: str,
        schema_cls: type[T],
        *,
        thinking_level: Optional[str] = None,
        timeout_s: Optional[float] = None,
    ) -> Optional[T]:
        """Structured JSON generation. ``thinking_level`` ("minimal" for plain extraction) and
        ``timeout_s`` are optional; on any error (timeout included) this returns None."""
        if self._client is None or not self._generation_allowed():
            return None
        try:
            res = self._generate(prompt, schema_cls, temperature=0.2,
                                 thinking_level=thinking_level, timeout_s=timeout_s)
            if res.text:
                return schema_cls.model_validate_json(res.text)
        except Exception as exc:
            logger.warning("Gemini JSON generation failed: %s", exc)
        return None

    def generate_json_from_file(
        self,
        prompt: str,
        data: bytes,
        mime_type: str,
        schema_cls: type[T],
        *,
        thinking_level: Optional[str] = None,
        timeout_s: Optional[float] = None,
    ) -> Optional[T]:
        """Multimodal structured extraction from raw file bytes (PDF, JPEG, PNG).

        Used for scanned / Canva / image-only PDFs and phone photos of CVs, where
        local text extraction yields nothing usable. Returns None offline or on error.
        """
        if self._client is None or not data or not self._generation_allowed():
            return None
        try:
            from google.genai import types  # type: ignore

            res = self._generate(
                [types.Part.from_bytes(data=data, mime_type=mime_type), prompt],
                schema_cls, temperature=0.1, thinking_level=thinking_level, timeout_s=timeout_s,
            )
            if res.text:
                return schema_cls.model_validate_json(res.text)
        except Exception as exc:
            logger.warning("Gemini multimodal JSON generation failed (%s): %s", mime_type, exc)
        return None
