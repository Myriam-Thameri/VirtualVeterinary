"""Tests unitaires et d'intégration pour le backend VirtualVet."""

from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from virtualvet.agents import ReportGeneratorAgent, StateExtractorAgent
from virtualvet.api import create_app
from virtualvet.config import VirtualVetConfig
from virtualvet.llm_client import (
    BaseLLMClient,
    LLMBackendError,
    LLMTimeoutError,
    OpenAICompatibleClient,
    _extract_json_object,
)
from virtualvet.rag.ingest import load_knowledge_base
from virtualvet.rag.retriever import ChromaVectorRetriever, InMemoryTfIdfRetriever
from virtualvet.schemas import AnimalCaseState
from virtualvet.session import SessionManager, VetSession


class FakeLLMClient(BaseLLMClient):
    """Client factice configurable pour tester les agents et erreurs sans réseau."""

    def __init__(self, reply: str = "Réponse simulée LLM.", exc: Exception | None = None) -> None:
        self.reply = reply
        self.exc = exc
        self.calls: list[dict] = []

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = 800,
    ) -> str:
        self.calls.append({"prompt": prompt, "system_prompt": system_prompt})
        if self.exc is not None:
            raise self.exc
        return self.reply


def _make_png_bytes(size: tuple[int, int] = (32, 32)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=(120, 160, 200)).save(buf, format="PNG")
    return buf.getvalue()


def test_state_extractor_boit_hydration_not_boiterie() -> None:
    extractor = StateExtractorAgent(FakeLLMClient(reply="{}"))
    state = AnimalCaseState()
    updated = extractor._apply_rule_extraction  # noqa: SLF001
    updated(state, "Mon chien boit normalement de l'eau et mange bien.")
    assert state.species == "dog"
    assert state.hydration == "normal"
    assert "boiterie" not in state.symptoms

    state2 = AnimalCaseState()
    updated(state2, "Mon chien boite de la patte arrière depuis hier.")
    assert "boiterie" in state2.symptoms
    assert state2.symptom_duration == "hier"


def test_state_extractor_urinary_red_flag_precision() -> None:
    extractor = StateExtractorAgent(FakeLLMClient(reply="{}"))
    safe_state = AnimalCaseState()
    extractor._apply_rule_extraction(safe_state, "Mon chat urine normalement aujourd'hui.")
    assert not safe_state.red_flags_detected

    urgent_state = AnimalCaseState()
    extractor._apply_rule_extraction(
        urgent_state, "Mon chat fait des efforts répétés dans la litière et n'urine pas."
    )
    assert urgent_state.red_flags_detected


def test_extract_json_object_handles_nested_and_fenced() -> None:
    raw = 'Voici le résultat :\n```json\n{"route": "symptom_triage", "nested": {"ok": true}}\n```\nMerci.'
    parsed = _extract_json_object(raw)
    assert parsed == {"route": "symptom_triage", "nested": {"ok": True}}


def test_openai_client_raises_typed_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = VirtualVetConfig(llm_backend="openai_compatible", openai_timeout_s=1.0)
    client = OpenAICompatibleClient(cfg)

    class TimeoutHttpxClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, *args, **kwargs):
            raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx, "Client", TimeoutHttpxClient)
    with pytest.raises(LLMTimeoutError):
        client.generate("Bonjour")


def test_report_generator_uses_llm_output() -> None:
    fake_json = json.dumps(
        {
            "general_hypotheses": ["Hypothèse LLM grounded test"],
            "action_plan_and_care": ["Conseil pratique LLM"],
            "follow_up_questions": ["Question suivi LLM ?"],
        }
    )
    agent = ReportGeneratorAgent(FakeLLMClient(reply=fake_json))
    state = AnimalCaseState(species="dog", symptoms=["vomissements"])
    report = agent.generate_report(state, chunks=[])
    assert report.general_hypotheses == ["Hypothèse LLM grounded test"]
    assert report.action_plan_and_care == ["Conseil pratique LLM"]
    assert report.follow_up_questions == ["Question suivi LLM ?"]


def test_chroma_retriever_sync_and_fallback(tmp_path: Path) -> None:
    kb_dir = Path(__file__).resolve().parents[1] / "data" / "knowledge_base"
    chunks = load_knowledge_base(kb_dir)
    assert len(chunks) >= 5

    class LocalHashEmbedding:
        """Embedder léger déterministe pour tester ChromaDB sans téléchargement réseau."""

        def name(self) -> str:
            return "local-hash-test"

        def __call__(self, input: list[str]) -> list[list[float]]:  # noqa: A002
            vectors: list[list[float]] = []
            for text in input:
                vec = [0.0] * 16
                for token in text.lower().split():
                    vec[hash(token) % 16] += 1.0
                norm = sum(x * x for x in vec) ** 0.5 or 1.0
                vectors.append([x / norm for x in vec])
            return vectors

        def embed_query(self, input: list[str]) -> list[list[float]]:  # noqa: A002
            return self(input)

    retriever = ChromaVectorRetriever(
        chunks=chunks,
        persist_dir=tmp_path / "chroma",
        collection_name="test_kb",
        embedding_function=LocalHashEmbedding(),
    )
    results = retriever.retrieve(
        "efforts urinaires litière", species="cat", topics=["red_flags"], top_k=2
    )
    assert results
    assert any("reviewed_on" in r.chunk.metadata for r in results)

    # Relax fallback if impossible topic/species combo
    relaxed = retriever.retrieve("nutrition chien", species="dog", topics=["breeds"], top_k=2)
    assert relaxed


def test_tfidf_and_multi_turn_session() -> None:
    cfg = VirtualVetConfig(llm_backend="mock", vision_backend="heuristic", rag_backend="tfidf")
    session = VetSession(config=cfg)
    r1 = session.send_message("Bonjour, mon chien a commencé à boiter.")
    assert r1.decision.route == "info_gathering"
    r2 = session.send_message("Il mange bien, boit normalement, il est actif depuis hier.")
    assert "boiterie" in r2.state.symptoms
    assert r2.decision.route == "final_report"


def test_api_chat_health_cors_and_errors() -> None:
    cfg = VirtualVetConfig(
        llm_backend="mock",
        vision_backend="heuristic",
        rag_backend="tfidf",
        max_image_bytes=1024,
        max_images_per_request=2,
    )
    app = create_app(config=cfg, session_manager=SessionManager(config=cfg))
    client = TestClient(app)

    # Health
    h = client.get("/health")
    assert h.status_code == 200
    assert h.json()["status"] == "ok"

    # CORS preflight
    pre = client.options(
        "/chat",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert pre.status_code == 200
    assert pre.headers.get("access-control-allow-origin") == "http://localhost:5173"

    # Valid text turn
    resp = client.post(
        "/chat",
        data={"message": "Mon chien vomit depuis hier.", "history": "[]"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["reply"]
    assert body["conversation_id"]

    # Valid image-only turn
    png = _make_png_bytes()
    resp_img = client.post(
        "/chat",
        data={"message": "", "history": "[]", "conversation_id": body["conversation_id"]},
        files=[("images", ("pet.png", png, "image/png"))],
    )
    assert resp_img.status_code == 200

    # Empty message + no images -> 400
    assert client.post("/chat", data={"message": "   ", "history": "[]"}).status_code == 400

    # Malformed history -> 400
    assert client.post("/chat", data={"message": "test", "history": "{bad"}).status_code == 400

    # Too many images -> 400
    many = client.post(
        "/chat",
        data={"message": "test"},
        files=[
            ("images", ("1.png", png, "image/png")),
            ("images", ("2.png", png, "image/png")),
            ("images", ("3.png", png, "image/png")),
        ],
    )
    assert many.status_code == 400

    # Oversized image -> 413
    big_bytes = b"\x89PNG" + (b"0" * 2048)
    too_big = client.post(
        "/chat",
        data={"message": "test"},
        files=[("images", ("big.png", big_bytes, "image/png"))],
    )
    assert too_big.status_code == 413

    # Unsupported MIME -> 415
    bad_mime = client.post(
        "/chat",
        data={"message": "test"},
        files=[("images", ("note.txt", b"hello", "text/plain"))],
    )
    assert bad_mime.status_code == 415

    # Corrupt image claiming image/png -> 415
    corrupt = client.post(
        "/chat",
        data={"message": "test"},
        files=[("images", ("fake.png", b"not-a-real-png", "image/png"))],
    )
    assert corrupt.status_code == 415


def test_api_llm_502_and_504_handlers() -> None:
    cfg = VirtualVetConfig(llm_backend="mock", vision_backend="heuristic", rag_backend="tfidf")

    mgr_502 = SessionManager(config=cfg, llm_client=FakeLLMClient(exc=LLMBackendError("down")))
    client_502 = TestClient(create_app(config=cfg, session_manager=mgr_502), raise_server_exceptions=False)
    r502 = client_502.post("/chat", data={"message": "Mon chien vomit"})
    assert r502.status_code == 502
    assert "detail" in r502.json()

    mgr_504 = SessionManager(config=cfg, llm_client=FakeLLMClient(exc=LLMTimeoutError("slow")))
    client_504 = TestClient(create_app(config=cfg, session_manager=mgr_504), raise_server_exceptions=False)
    r504 = client_504.post("/chat", data={"message": "Mon chien vomit"})
    assert r504.status_code == 504
    assert "detail" in r504.json()
