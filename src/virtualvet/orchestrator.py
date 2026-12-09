"""Orchestrateur intelligent : décision de route, slot-filling, RAG et coordination des agents."""

from __future__ import annotations

import re
from dataclasses import dataclass

from virtualvet.agents import (
    BreedIdentificationAgent,
    InfoGatheringAgent,
    NutritionAgent,
    ReportGeneratorAgent,
    StateExtractorAgent,
    SymptomTriageAgent,
    _state_summary_for_prompt,
)
from virtualvet.config import VirtualVetConfig
from virtualvet.llm_client import BaseLLMClient, MockOrRuleFallbackClient
from virtualvet.prompts import ORCHESTRATOR_PROMPT, SYSTEM_BASE_FR
from virtualvet.rag.retriever import BaseRetriever
from virtualvet.rag.schemas import RetrievedChunk
from virtualvet.schemas import (
    AnimalCaseState,
    ConversationTurn,
    ImageObservation,
    OrchestratorDecision,
    RouteName,
)

VALID_RAG_TOPICS = {"triage", "nutrition", "breeds", "red_flags", "general"}

TOPIC_ALIASES = {
    "hydration": "triage",
    "dehydration": "triage",
    "water intake": "triage",
    "water": "triage",
    "symptoms": "triage",
    "symptom": "triage",
    "emergency": "red_flags",
    "emergencies": "red_flags",
    "urgent": "red_flags",
    "food": "nutrition",
    "diet": "nutrition",
    "feeding": "nutrition",
    "breed": "breeds",
}


def _normalize_rag_topics(raw_topics: object) -> list[str]:
    """Filtre et normalise les topics renvoyés par le LLM vers les valeurs autorisées."""
    if not isinstance(raw_topics, list):
        return ["triage"]
    normalized: list[str] = []
    for item in raw_topics:
        if not isinstance(item, str):
            continue
        key = item.strip().lower()
        mapped = key if key in VALID_RAG_TOPICS else TOPIC_ALIASES.get(key)
        if mapped and mapped not in normalized:
            normalized.append(mapped)
    return normalized or ["triage"]


@dataclass
class TurnResult:
    """Résultat complet d'un tour orchestré."""

    reply_text: str
    decision: OrchestratorDecision
    state: AnimalCaseState
    retrieved_chunks: list[RetrievedChunk]


class VirtualVetOrchestrator:
    """Coordonne l'extraction d'état, le routage d'intentions, le RAG et les agents spécialisés."""

    def __init__(
        self,
        config: VirtualVetConfig,
        llm_client: BaseLLMClient,
        retriever: BaseRetriever,
    ) -> None:
        self.config = config
        self.llm_client = llm_client
        self.retriever = retriever
        self.state_extractor = StateExtractorAgent(llm_client)
        self.info_gatherer = InfoGatheringAgent(
            llm_client, max_questions=config.max_missing_slots_per_turn
        )
        self.triage_agent = SymptomTriageAgent(llm_client)
        self.breed_agent = BreedIdentificationAgent(llm_client)
        self.nutrition_agent = NutritionAgent(llm_client)
        self.report_agent = ReportGeneratorAgent(llm_client)

    def decide_route(
        self,
        state: AnimalCaseState,
        user_text: str,
        new_observations: list[ImageObservation],
        history: list[ConversationTurn],
    ) -> OrchestratorDecision:
        """Détermine la route optimale à partir de l'état, du message et des images."""
        low = user_text.lower()
        missing = state.missing_triage_fields()
        urgency_flag = bool(state.red_flags_detected)

        # 1. Rapport final demandé ou suffisamment d'informations réunies après échanges
        assistant_turns = sum(1 for t in history if t.role == "assistant")
        if state.report_requested:
            return OrchestratorDecision(
                route="final_report",
                rationale="Rapport ou bilan explicitement demandé par l'utilisateur.",
                missing_fields=missing,
                urgency_flag=urgency_flag,
                rag_topics=["triage", "red_flags", "nutrition", "breeds"],
            )

        if state.has_enough_triage_context() and assistant_turns >= 1:
            return OrchestratorDecision(
                route="final_report",
                rationale="Contexte symptomique et paramètres clés suffisamment réunis pour produire un rapport complet.",
                missing_fields=missing,
                urgency_flag=urgency_flag,
                rag_topics=["triage", "red_flags"],
            )

        # 2. Identification de race
        breed_intent = any(
            k in low for k in ("race", "quelle race", "croisé", "croise", "morphologie", "pelage")
        ) or (
            bool(new_observations)
            and not state.symptoms
            and not any(k in low for k in ("croquettes", "pâtée", "patee", "nourrir", "alimentation"))
        )
        if breed_intent:
            return OrchestratorDecision(
                route="breed_identification",
                rationale="Demande ou indices visuels orientés vers l'identification de race.",
                missing_fields=[],
                urgency_flag=urgency_flag,
                rag_topics=["breeds", "general"],
            )

        # 3. Conseil nutritionnel
        nutrition_intent = any(
            k in low
            for k in (
                "croquettes",
                "pâtée",
                "patee",
                "ration",
                "alimentation",
                "nourrir",
                "portion",
                "quantité",
                "quantite",
                "intolérance",
                "intolerance",
            )
        )
        if nutrition_intent and not state.symptoms:
            return OrchestratorDecision(
                route="nutrition_advice",
                rationale="Question centrée sur l'alimentation et les repères nutritionnels.",
                missing_fields=[],
                urgency_flag=urgency_flag,
                rag_topics=["nutrition", "general"],
            )

        # 4. Symptômes / triage : si urgence vitale -> triage direct, sinon vérifier si infos clés manquent
        symptom_intent = bool(state.symptoms) or bool(
            re.search(
                r"\b(?:malade|sympt[ôo]me|douleur|blessure|qu'a[- ]t[- ]il|quoi faire|"
                r"vomis|diarrh|boit(?:e|er|ait|ent|erie)|toux|tousse)\b",
                low,
            )
        )

        if urgency_flag:
            return OrchestratorDecision(
                route="symptom_triage",
                rationale="Signe d'alerte détecté : priorité à l'orientation de triage et aux urgences.",
                missing_fields=missing,
                urgency_flag=True,
                rag_topics=["red_flags", "triage"],
            )

        if symptom_intent:
            critical_missing = [
                f
                for f in missing
                if f in {"species", "appetite", "hydration", "energy", "symptoms", "symptom_duration"}
            ]
            if len(critical_missing) >= 2:
                return OrchestratorDecision(
                    route="info_gathering",
                    rationale="Informations essentielles manquantes pour évaluer le symptôme.",
                    missing_fields=critical_missing,
                    urgency_flag=False,
                    rag_topics=["triage", "red_flags"],
                )
            return OrchestratorDecision(
                route="symptom_triage",
                rationale="Symptômes et paramètres clés suffisamment renseignés pour un triage documenté.",
                missing_fields=missing,
                urgency_flag=False,
                rag_topics=["triage", "red_flags"],
            )

        # 5. Si un LLM réel est disponible et le message est ambigu, affiner la décision
        if not isinstance(self.llm_client, MockOrRuleFallbackClient) and user_text.strip():
            parsed = self.llm_client.generate_json(
                prompt=(
                    f"{ORCHESTRATOR_PROMPT}\n"
                    f"État résumé :\n{_state_summary_for_prompt(state)}\n"
                    f"Message : {user_text}"
                ),
                system_prompt=SYSTEM_BASE_FR,
                fallback={"route": "info_gathering" if missing else "symptom_triage"},
                max_tokens=150,
            )
            chosen: RouteName = parsed.get("route", "info_gathering")  # type: ignore[assignment]
            clean_topics = _normalize_rag_topics(parsed.get("rag_topics"))
            if chosen in (
                "symptom_triage",
                "breed_identification",
                "nutrition_advice",
                "info_gathering",
                "final_report",
            ):
                return OrchestratorDecision(
                    route=chosen,
                    rationale=str(parsed.get("rationale", "Routage LLM")),
                    missing_fields=missing,
                    urgency_flag=urgency_flag,
                    rag_topics=clean_topics,
                )

        # Par défaut : collecte ciblée des informations manquantes
        return OrchestratorDecision(
            route="info_gathering",
            rationale="Demande générale ou incomplète : collecte ciblée d'informations.",
            missing_fields=missing,
            urgency_flag=urgency_flag,
            rag_topics=["general", "triage"],
        )

    def handle_turn(
        self,
        state: AnimalCaseState,
        history: list[ConversationTurn],
        user_text: str,
        new_observations: list[ImageObservation],
    ) -> TurnResult:
        """Exécute un tour complet : mise à jour d'état -> décision -> RAG -> agent spécialiste."""
        updated_state = self.state_extractor.update_state(
            state=state,
            user_text=user_text,
            new_observations=new_observations,
        )
        decision = self.decide_route(
            state=updated_state,
            user_text=user_text,
            new_observations=new_observations,
            history=history,
        )
        chunks = self.retriever.retrieve_for_state(
            state=updated_state,
            route=decision.route,
            topics=decision.rag_topics,
            extra_query=user_text,
            top_k=self.config.rag_top_k,
        )

        if decision.route == "info_gathering":
            reply = self.info_gatherer.respond(updated_state, decision.missing_fields, chunks)
        elif decision.route == "breed_identification":
            reply = self.breed_agent.respond(updated_state, chunks)
        elif decision.route == "nutrition_advice":
            reply = self.nutrition_agent.respond(updated_state, chunks)
        elif decision.route == "final_report":
            report = self.report_agent.generate_report(updated_state, chunks)
            reply = report.to_markdown()
        else:
            reply = self.triage_agent.respond(updated_state, chunks)

        return TurnResult(
            reply_text=reply,
            decision=decision,
            state=updated_state,
            retrieved_chunks=chunks,
        )