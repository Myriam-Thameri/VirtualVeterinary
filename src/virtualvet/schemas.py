"""Schémas de données Pydantic v2 pour l'état, la vision, le routage et le rapport."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, Field

SpeciesType = Literal["cat", "dog", "unknown"]
AppetiteStatus = Literal["normal", "reduced", "none", "increased", "unknown"]
HydrationStatus = Literal["normal", "reduced", "none", "increased", "unknown"]
EnergyStatus = Literal["active", "lethargic", "agitated", "unknown"]
RouteName = Literal[
    "symptom_triage",
    "breed_identification",
    "nutrition_advice",
    "info_gathering",
    "final_report",
]
UrgencyLevel = Literal["low", "moderate", "high", "emergency"]


class ImageObservation(BaseModel):
    """Observations visuelles factuelles extraites d'une image."""

    image_path: str
    is_readable: bool = True
    visibility_limitations: list[str] = Field(default_factory=list)
    species_hint: SpeciesType = "unknown"
    breed_hints: list[str] = Field(default_factory=list)
    morphology_notes: list[str] = Field(default_factory=list)
    visible_signs: list[str] = Field(default_factory=list)
    environment_notes: list[str] = Field(default_factory=list)
    summary_fr: str = ""


class AnimalCaseState(BaseModel):
    """État structuré évolutif du dossier animal au fil de la conversation."""

    species: SpeciesType = "unknown"
    breed: str | None = None
    breed_confidence: Literal["low", "medium", "high", "unknown"] = "unknown"
    age_description: str | None = None
    weight_kg: float | None = None
    recent_weight_loss: bool | None = None

    appetite: AppetiteStatus = "unknown"
    hydration: HydrationStatus = "unknown"
    energy: EnergyStatus = "unknown"

    symptoms: list[str] = Field(default_factory=list)
    symptom_duration: str | None = None
    symptom_evolution: str | None = None
    red_flags_detected: list[str] = Field(default_factory=list)

    diet_current: str | None = None
    nutrition_goals_or_issues: list[str] = Field(default_factory=list)

    image_observations: list[ImageObservation] = Field(default_factory=list)
    user_notes: list[str] = Field(default_factory=list)
    report_requested: bool = False

    def missing_triage_fields(self) -> list[str]:
        """Identifie les champs clés manquants pour un triage symptomique fiable."""
        missing: list[str] = []
        if self.species == "unknown":
            missing.append("species")
        if self.age_description is None:
            missing.append("age_description")
        if self.weight_kg is None and self.recent_weight_loss is None:
            missing.append("weight_or_loss")
        if self.appetite == "unknown":
            missing.append("appetite")
        if self.hydration == "unknown":
            missing.append("hydration")
        if self.energy == "unknown":
            missing.append("energy")
        if not self.symptoms:
            missing.append("symptoms")
        if self.symptom_duration is None:
            missing.append("symptom_duration")
        return missing

    def has_enough_triage_context(self) -> bool:
        """Indique si l'essentiel est réuni pour orienter ou rédiger un rapport."""
        critical_missing = [
            f
            for f in self.missing_triage_fields()
            if f in {"species", "appetite", "hydration", "energy", "symptoms"}
        ]
        return len(critical_missing) <= 1 and bool(self.symptoms)


class OrchestratorDecision(BaseModel):
    """Décision de routage produite par l'orchestrateur à chaque tour."""

    route: RouteName
    rationale: str
    missing_fields: list[str] = Field(default_factory=list)
    urgency_flag: bool = False
    rag_topics: list[Literal["triage", "nutrition", "breeds", "red_flags", "general"]] = Field(
        default_factory=list
    )


class ConversationTurn(BaseModel):
    """Un tour de conversation (utilisateur ou assistant)."""

    role: Literal["user", "assistant"]
    content: str
    image_paths: list[str] = Field(default_factory=list)
    route_used: RouteName | None = None
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class FinalVetReport(BaseModel):
    """Rapport structuré final (objet Pydantic + rendu Markdown)."""

    urgency_level: UrgencyLevel = "moderate"
    animal_profile_and_facts: str
    general_hypotheses: list[str] = Field(default_factory=list)
    rag_references_summary: str
    cited_sources: list[str] = Field(default_factory=list)
    action_plan_and_care: list[str] = Field(default_factory=list)
    emergency_red_flags: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
    disclaimer: str = (
        "Cet outil fournit une aide à l'organisation des informations et des repères généraux ; "
        "il n'établit pas de diagnostic médical et ne remplace pas l'examen d'un vétérinaire."
    )

    def to_markdown(self) -> str:
        """Rend le rapport final en Markdown clair et structuré en français."""
        urgency_labels = {
            "low": "Faible (surveillance attentive)",
            "moderate": "Modérée (consultation vétérinaire recommandée rapidement)",
            "high": "Élevée (consultation vétérinaire sous peu conseillée)",
            "emergency": "URGENCE VÉTÉRINAIRE IMMÉDIATE",
        }
        lines: list[str] = [
            "# Rapport de synthèse — VirtualVet",
            "",
            f"**Niveau d'urgence estimé :** {urgency_labels[self.urgency_level]}",
            "",
            "## 1. Profil de l'animal & synthèse des faits",
            self.animal_profile_and_facts,
            "",
            "## 2. Hypothèses & pistes d'orientation générales (non diagnostiques)",
        ]
        for item in self.general_hypotheses:
            lines.append(f"- {item}")

        lines.extend(
            [
                "",
                "## 3. Repères vétérinaires de référence",
                self.rag_references_summary,
            ]
        )
        if self.cited_sources:
            lines.append("**Sources mobilisées :** " + ", ".join(self.cited_sources))

        lines.extend(
            [
                "",
                "## 4. Conduite à tenir & conseils pratiques",
            ]
        )
        for item in self.action_plan_and_care:
            lines.append(f"- {item}")

        lines.extend(
            [
                "",
                "## 5. Évaluation de l'urgence & signes d'alerte immédiate",
            ]
        )
        for item in self.emergency_red_flags:
            lines.append(f"- {item}")

        lines.extend(
            [
                "",
                "## 6. Éléments complémentaires à observer / questions",
            ]
        )
        for item in self.follow_up_questions:
            lines.append(f"- {item}")

        lines.extend(["", f"> *{self.disclaimer}*"])
        return "\n".join(lines)