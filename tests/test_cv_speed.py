"""CV reading asks Gemini for minimal thinking and a request timeout (it was 10s+ per upload)."""
from __future__ import annotations

from types import SimpleNamespace

from app.ai.client import AIClient
from app.ai.cv_parser import parse_cv
from app.config import Settings
from app.models import StructuredCV

CV_TEXT = (
    "Andi Contoh\nS1 Teknik Kimia, Universitas Indonesia, 2025, IPK 3.6\n"
    "Skills: Python, Excel, SQL, Aspen HYSYS\nPengalaman: Magang di PT Pertamina, analisis data proses."
)


class _Models:
    def __init__(self, reject_thinking: bool = False) -> None:
        self.configs: list[object] = []
        self.reject_thinking = reject_thinking

    def generate_content(self, *, model, contents, config):
        self.configs.append(config)
        if self.reject_thinking and getattr(config, "thinking_config", None) is not None:
            raise ValueError("400 INVALID_ARGUMENT: thinking_level is not supported for this model")
        out = StructuredCV(full_name="Andi Contoh", skills=["Python"], inferred_roles=["Process Engineer"])
        return SimpleNamespace(text=out.model_dump_json())

    def embed_content(self, **_kw):
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.1] * 8)])


def _client(models: _Models, **overrides) -> AIClient:
    ai = AIClient(Settings(gemini_api_key="", max_daily_gemini_calls=0, **overrides))
    ai._client = SimpleNamespace(models=models)
    return ai


def test_cv_parse_sends_minimal_thinking_and_timeout():
    models = _Models()
    structured, _ = parse_cv(CV_TEXT, _client(models), source="pdf")
    assert structured.parse_method == "pdf:gemini"
    cfg = models.configs[0]
    assert str(cfg.thinking_config.thinking_level).lower().endswith("minimal")
    assert cfg.http_options.timeout == 20_000


def test_thinking_level_can_be_turned_off():
    models = _Models()
    parse_cv(CV_TEXT, _client(models, gemini_cv_thinking_level=""), source="pdf")
    assert models.configs[0].thinking_config is None


def test_model_rejecting_thinking_level_retries_without_it():
    models = _Models(reject_thinking=True)
    ai = _client(models)
    structured, _ = parse_cv(CV_TEXT, ai, source="pdf")
    assert structured.parse_method == "pdf:gemini"
    assert [c.thinking_config is None for c in models.configs] == [False, True]
    # Remembered: the next upload goes straight out without it.
    parse_cv(CV_TEXT, ai, source="pdf")
    assert models.configs[-1].thinking_config is None
    assert len(models.configs) == 3


def test_other_generation_calls_keep_model_default_thinking():
    models = _Models()
    _client(models).generate_json("hi", StructuredCV)
    assert models.configs[0].thinking_config is None
    assert models.configs[0].http_options is None
