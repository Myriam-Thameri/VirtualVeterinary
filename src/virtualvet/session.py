"""Gestion de la session conversationnelle continue, mémoire d'état et registre multi-sessions."""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from virtualvet.config import VirtualVetConfig, get_config
from virtualvet.llm_client import BaseLLMClient, build_llm_client
from virtualvet.orchestrator import TurnResult, VirtualVetOrchestrator
from virtualvet.rag.retriever import BaseRetriever, build_retriever
from virtualvet.schemas import AnimalCaseState, ConversationTurn
from virtualvet.vision import ImageAnalyzer


@dataclass
class VetSession:
    """Maintient l'historique complet des messages et l'état structuré de l'animal."""

    config: VirtualVetConfig = field(default_factory=get_config)
    llm_client: BaseLLMClient | None = None
    retriever: BaseRetriever | None = None
    vision_analyzer: ImageAnalyzer | None = None
    state: AnimalCaseState = field(default_factory=AnimalCaseState)
    history: list[ConversationTurn] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self) -> None:
        if self.llm_client is None:
            self.llm_client = build_llm_client(self.config)
        if self.retriever is None:
            self.retriever = build_retriever(self.config)
        if self.vision_analyzer is None:
            self.vision_analyzer = ImageAnalyzer(config=self.config)
        self.orchestrator = VirtualVetOrchestrator(
            config=self.config,
            llm_client=self.llm_client,
            retriever=self.retriever,
        )

    def hydrate_from_history(self, raw_history: list[dict[str, Any]]) -> None:
        """Reconstruit l'historique et l'état de base si la session vient d'être réinstanciée."""
        if self.history or not raw_history:
            return
        for item in raw_history[-20:]:
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if role not in ("user", "assistant") or not content:
                continue
            self.history.append(ConversationTurn(role=role, content=content))
            if role == "user":
                self.state.user_notes.append(content)
                self.orchestrator.state_extractor._apply_rule_extraction(self.state, content)

    def send_message(
        self,
        text: str = "",
        image_paths: list[str] | None = None,
        image_bytes: list[tuple[str, bytes]] | None = None,
    ) -> TurnResult:
        """Envoie du texte, des images (chemins ou octets en mémoire), et met à jour la mémoire."""
        imgs = list(image_paths) if image_paths else []
        byte_items = list(image_bytes) if image_bytes else []

        observations = []
        if imgs:
            observations.extend(self.vision_analyzer.analyze_images(imgs))
        if byte_items:
            observations.extend(self.vision_analyzer.analyze_image_bytes(byte_items))

        image_labels = imgs + [name for name, _ in byte_items]
        self.history.append(
            ConversationTurn(
                role="user",
                content=text,
                image_paths=image_labels,
            )
        )

        result = self.orchestrator.handle_turn(
            state=self.state,
            history=self.history,
            user_text=text,
            new_observations=observations,
        )
        self.state = result.state

        self.history.append(
            ConversationTurn(
                role="assistant",
                content=result.reply_text,
                route_used=result.decision.route,
            )
        )
        return result


class SessionManager:
    """Registre thread-safe des sessions actives identifiées par conversation_id."""

    def __init__(
        self,
        config: VirtualVetConfig | None = None,
        llm_client: BaseLLMClient | None = None,
        retriever: BaseRetriever | None = None,
        vision_analyzer: ImageAnalyzer | None = None,
    ) -> None:
        self.config = config or get_config()
        self.llm_client = llm_client or build_llm_client(self.config)
        self.retriever = retriever or build_retriever(self.config)
        self.vision_analyzer = vision_analyzer or ImageAnalyzer(config=self.config)
        self._sessions: dict[str, tuple[VetSession, float]] = {}
        self._lock = threading.Lock()
        self.inference_lock = threading.Lock()

    def _evict_expired(self, now: float) -> None:
        ttl = self.config.session_ttl_s
        if ttl <= 0:
            return
        expired = [cid for cid, (_, ts) in self._sessions.items() if now - ts > ttl]
        for cid in expired:
            del self._sessions[cid]

    def get_or_create(
        self,
        conversation_id: str | None = None,
        raw_history: list[dict[str, Any]] | None = None,
    ) -> tuple[str, VetSession]:
        """Retourne (conversation_id, VetSession) et réhydrate l'état si nécessaire."""
        cid = (conversation_id or "").strip() or str(uuid.uuid4())
        now = time.monotonic()

        with self._lock:
            self._evict_expired(now)
            entry = self._sessions.get(cid)
            if entry is None:
                session = VetSession(
                    config=self.config,
                    llm_client=self.llm_client,
                    retriever=self.retriever,
                    vision_analyzer=self.vision_analyzer,
                )
                if raw_history:
                    session.hydrate_from_history(raw_history)
                self._sessions[cid] = (session, now)
                return cid, session

            session, _ = entry
            self._sessions[cid] = (session, now)
            return cid, session

    def active_count(self) -> int:
        with self._lock:
            self._evict_expired(time.monotonic())
            return len(self._sessions)
