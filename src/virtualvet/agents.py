"""Agents spécialisés : extraction d'état, relance ciblée, triage, races, nutrition et rapport."""

from __future__ import annotations

import json
import re

from virtualvet.llm_client import BaseLLMClient, MockOrRuleFallbackClient
from virtualvet.prompts import (
    FINAL_REPORT_PROMPT,
    INFO_GATHERING_PROMPT,
    STATE_EXTRACTION_PROMPT,
    SYSTEM_BASE_FR,
)
from virtualvet.rag.schemas import RetrievedChunk
from virtualvet.schemas import (
    AnimalCaseState,
    FinalVetReport,
    ImageObservation,
    UrgencyLevel,
)

RED_FLAG_KEYWORDS: dict[str, str] = {
    "respire mal": "Détresse respiratoire ou essoufflement marqué",
    "essouffl": "Essoufflement anormal",
    "convulsion": "Convulsions ou crises neurologiques",
    "inconscient": "Perte de conscience ou affaissement",
    "sang": "Saignement ou présence de sang",
    "empoison": "Suspicion d'intoxication ou ingestion toxique",
    "toxique": "Ingestion potentielle de substance toxique",
    "chocolat": "Ingestion de chocolat",
    "raisin": "Ingestion de raisin",
    "antigel": "Ingestion d'antigel",
    "gencive pâle": "Muqueuses / gencives pâles ou bleutées",
    "gencives pâles": "Muqueuses / gencives pâles ou bleutées",
}

URINARY_RED_FLAG_PATTERN = re.compile(
    r"\b(?:"
    r"n[' ]?urine\s+pas|"
    r"ne\s+peut\s+pas\s+uriner|"
    r"impossible\s+d[' ]?uriner|"
    r"difficult[ée]s?\s+[àa]\s+uriner|"
    r"efforts?\s+(?:r[ée]p[ée]t[ée]s?\s+)?(?:dans\s+la\s+liti[èe]re|pour\s+uriner)|"
    r"blocage\s+urinaire|"
    r"n[' ]?arrive\s+pas\s+[àa]\s+uriner|"
    r"urine\s+plus"
    r")\b"
)

SYMPTOM_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bvomi[trs]|\bvomiss"), "vomissements"),
    (re.compile(r"\bdiarrh"), "diarrhée"),
    (re.compile(r"\bboit(?:e|er|ait|ent|euse|eux|erie)\b"), "boiterie"),
    (re.compile(r"\b(?:toux|tousse[rz]?|toussait)\b"), "toux"),
    (re.compile(r"\b[ée]ternu"), "éternuements"),
    (re.compile(r"\b(?:gratt|d[ée]mange)"), "démangeaisons / grattage"),
    (re.compile(r"\bfi[èe]vre\b"), "fièvre suspectée"),
    (re.compile(r"\bhal[èe]t"), "halètement"),
)

SPECIES_FR: dict[str, str] = {
    "dog": "chien",
    "cat": "chat",
}

BREED_CONFIDENCE_FR: dict[str, str] = {
    "low": "indice faible",
    "medium": "indice modéré",
    "high": "indice élevé",
}

APPETITE_FR: dict[str, str] = {
    "normal": "normal",
    "reduced": "diminué",
    "none": "absent (ne mange pas)",
    "increased": "augmenté",
}

HYDRATION_FR: dict[str, str] = {
    "normal": "normale",
    "reduced": "diminuée",
    "none": "absente (ne boit pas)",
    "increased": "augmentée",
}

ENERGY_FR: dict[str, str] = {
    "active": "habituelle / active",
    "lethargic": "diminuée (fatigue ou abattement)",
    "agitated": "agitée",
}

CONCISE_ALERT_REMINDER_FR = (
    "Par prudence, si vous observez des difficultés respiratoires, un abattement important, "
    "du sang ou une impossibilité d'uriner, contactez un vétérinaire sans attendre."
)


def _format_rag_context(chunks: list[RetrievedChunk]) -> tuple[str, list[str]]:
    """Formate les fiches de référence récupérées en français naturel et retourne (texte, sources)."""
    if not chunks:
        return (
            "Aucune fiche vétérinaire de référence spécifique n'est disponible pour cette question.",
            [],
        )
    sources: list[str] = []
    blocks: list[str] = []
    for rc in chunks:
        if rc.chunk.source not in sources:
            sources.append(rc.chunk.source)
        blocks.append(f"- **{rc.chunk.title}** ({rc.chunk.source}) : {rc.chunk.content}")
    return "\n".join(blocks), sources


def _format_observations_fr(
    observations: list[ImageObservation],
    known_species: str = "unknown",
) -> list[str]:
    """Formate les observations d'images en phrases françaises propres sans étiquette contradictoire."""
    lines: list[str] = []
    for obs in observations:
        if not obs.is_readable:
            continue
        detail = obs.summary_fr.strip()
        if not detail:
            continue
        if (
            known_species == "unknown"
            and obs.species_hint in SPECIES_FR
            and SPECIES_FR[obs.species_hint] not in detail.lower()
        ):
            lines.append(f"{detail} (animal évoquant un {SPECIES_FR[obs.species_hint]})")
        else:
            lines.append(detail)
    return lines


def _state_summary_for_prompt(state: AnimalCaseState) -> str:
    """Sérialise les faits connus sur l'animal en français naturel, sans valeurs Python brutes."""
    parts: list[str] = []

    if state.species in SPECIES_FR:
        parts.append(f"Espèce : {SPECIES_FR[state.species]}")
    else:
        parts.append("Espèce : non encore précisée")

    if state.breed:
        if state.breed_confidence in BREED_CONFIDENCE_FR:
            parts.append(
                f"Race évoquée : {state.breed} ({BREED_CONFIDENCE_FR[state.breed_confidence]})"
            )
        else:
            parts.append(f"Race évoquée : {state.breed}")

    if state.age_description:
        parts.append(f"Âge : {state.age_description}")
    if state.weight_kg is not None:
        parts.append(f"Poids : {state.weight_kg:g} kg")
    if state.recent_weight_loss is True:
        parts.append("Perte de poids récente : oui")
    elif state.recent_weight_loss is False:
        parts.append("Perte de poids récente : non")

    if state.appetite in APPETITE_FR:
        parts.append(f"Appétit : {APPETITE_FR[state.appetite]}")
    if state.hydration in HYDRATION_FR:
        parts.append(f"Hydratation : {HYDRATION_FR[state.hydration]}")
    if state.energy in ENERGY_FR:
        parts.append(f"Énergie : {ENERGY_FR[state.energy]}")

    if state.symptoms:
        parts.append("Symptômes décrits : " + ", ".join(state.symptoms))
    if state.symptom_duration:
        parts.append(f"Durée : {state.symptom_duration}")
    if state.symptom_evolution:
        parts.append(f"Évolution : {state.symptom_evolution}")
    if state.red_flags_detected:
        parts.append("Signes d'alerte repérés : " + ", ".join(state.red_flags_detected))
    if state.diet_current:
        parts.append(f"Alimentation habituelle : {state.diet_current}")

    obs_lines = _format_observations_fr(state.image_observations)
    if obs_lines:
        parts.append("Éléments visibles sur les photos : " + " ; ".join(obs_lines))

    if state.user_notes:
        parts.append("Dernier message de l'utilisateur : " + state.user_notes[-1])

    return "\n".join(parts)


class StateExtractorAgent:
    """Met à jour AnimalCaseState à partir du texte utilisateur et des observations d'images."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        self.llm_client = llm_client

    @staticmethod
    def _has_rule_signal(state: AnimalCaseState) -> bool:
        return any(
            [
                state.species != "unknown",
                bool(state.symptoms),
                bool(state.red_flags_detected),
                state.diet_current is not None,
                state.report_requested,
                state.appetite != "unknown",
                state.hydration != "unknown",
                state.energy != "unknown",
                state.age_description is not None,
                state.weight_kg is not None,
            ]
        )

    def update_state(
        self,
        state: AnimalCaseState,
        user_text: str,
        new_observations: list[ImageObservation],
    ) -> AnimalCaseState:
        is_first_turn_no_image = (
            len(state.user_notes) == 0
            and len(state.image_observations) == 0
            and len(new_observations) == 0
        )
        updated = state.model_copy(deep=True)

        if new_observations:
            updated.image_observations.extend(new_observations)
            for obs in new_observations:
                if updated.species == "unknown" and obs.species_hint != "unknown":
                    updated.species = obs.species_hint
                if updated.breed is None and obs.breed_hints:
                    updated.breed = obs.breed_hints[0]
                    updated.breed_confidence = "low"

        if user_text.strip():
            updated.user_notes.append(user_text.strip())
            self._apply_rule_extraction(updated, user_text)

        # Sur le premier tour sans image, évite un appel LLM d'extraction si les règles suffisent.
        if is_first_turn_no_image and self._has_rule_signal(updated):
            return updated

        if not isinstance(self.llm_client, MockOrRuleFallbackClient) and user_text.strip():
            fallback_dict = updated.model_dump(
                include={
                    "species",
                    "breed",
                    "breed_confidence",
                    "age_description",
                    "weight_kg",
                    "recent_weight_loss",
                    "appetite",
                    "hydration",
                    "energy",
                    "symptoms",
                    "symptom_duration",
                    "symptom_evolution",
                    "red_flags_detected",
                    "diet_current",
                    "nutrition_goals_or_issues",
                    "report_requested",
                }
            )
            extracted = self.llm_client.generate_json(
                prompt=(
                    f"{STATE_EXTRACTION_PROMPT}\n"
                    f"État actuel (JSON) : {json.dumps(fallback_dict, ensure_ascii=False)}\n"
                    f"Message utilisateur : {user_text}"
                ),
                system_prompt=SYSTEM_BASE_FR,
                fallback=fallback_dict,
                max_tokens=220,
            )
            self._merge_extracted_dict(updated, extracted)

        return updated

    def _apply_rule_extraction(self, state: AnimalCaseState, text: str) -> None:
        low = text.lower()

        # Espèce
        if re.search(r"\b(chat|chaton|félin|felin|matou)\b", low):
            state.species = "cat"
        elif re.search(r"\b(chien|chiot|chienne|canin)\b", low):
            state.species = "dog"

        # Demande explicite de rapport / synthèse
        if any(
            k in low
            for k in ("rapport", "bilan", "synthèse", "synthese", "récapitulatif", "recapitulatif")
        ):
            state.report_requested = True

        # Âge
        age_match = re.search(r"(\d+\s*(?:ans?|an|mois|semaines?))", low)
        if age_match:
            state.age_description = age_match.group(1)

        # Poids & perte de poids
        weight_match = re.search(r"(\d+(?:[.,]\d+)?)\s*(?:kg|kilos?)", low)
        if weight_match:
            try:
                state.weight_kg = float(weight_match.group(1).replace(",", "."))
            except ValueError:
                pass
        if any(
            k in low
            for k in (
                "pas de perte de poids",
                "aucune perte de poids",
                "pas perdu de poids",
                "pas perdu du poids",
                "poids stable",
            )
        ):
            state.recent_weight_loss = False
        elif any(
            k in low
            for k in ("perdu du poids", "amaigri", "maigri", "perte de poids")
        ):
            state.recent_weight_loss = True

        # Appétit
        if any(
            k in low
            for k in (
                "mange plus",
                "aucun appétit",
                "aucun appetit",
                "refuse de manger",
                "ne mange pas",
            )
        ):
            state.appetite = "none"
        elif any(
            k in low
            for k in ("mange un peu", "peu d'appétit", "peu d'appetit", "picore", "moins d'appétit")
        ):
            state.appetite = "reduced"
        elif any(k in low for k in ("mange beaucoup", "faim constante", "boulimie")):
            state.appetite = "increased"
        elif any(k in low for k in ("mange bien", "mange normalement", "bon appétit", "bon appetit")):
            state.appetite = "normal"

        # Hydratation
        if any(
            k in low for k in ("boit plus", "beaucoup d'eau", "soif intense", "boit énormément")
        ):
            state.hydration = "increased"
        elif any(k in low for k in ("boit pas", "ne boit plus", "aucune eau", "refuse de boire")):
            state.hydration = "none"
        elif any(k in low for k in ("boit peu", "boit un peu", "boit moins")):
            state.hydration = "reduced"
        elif any(k in low for k in ("boit bien", "boit normalement", "boit de l'eau")):
            state.hydration = "normal"

        # Énergie
        if any(
            k in low
            for k in (
                "abattu",
                "léthargique",
                "lethargique",
                "très faible",
                "faible",
                "prostré",
                "mou",
            )
        ):
            state.energy = "lethargic"
        elif any(k in low for k in ("agité", "agite", "nerveux", "ne tient pas en place")):
            state.energy = "agitated"
        elif re.search(r"\b(actif|active|joueur|joueuse|en forme)\b", low):
            if state.energy == "unknown":
                state.energy = "active"

        # Durée & évolution
        dur_match = re.search(
            r"(?:depuis|il y a)\s+(\d+\s*(?:heures?|h|jours?|semaines?|mois)|hier|ce matin)",
            low,
        )
        if dur_match:
            state.symptom_duration = dur_match.group(1)
        if any(k in low for k in ("s'aggrave", "empire", "de pire en pire")):
            state.symptom_evolution = "en aggravation"
        elif any(k in low for k in ("mieux", "s'améliore", "s'ameliore", "diminue")):
            state.symptom_evolution = "en amélioration"
        elif any(k in low for k in ("stable", "pareil", "constant")):
            state.symptom_evolution = "stable"

        # Symptômes courants
        for pattern, label in SYMPTOM_PATTERNS:
            if pattern.search(low) and label not in state.symptoms:
                state.symptoms.append(label)

        # Signes d'alerte
        for needle, flag in RED_FLAG_KEYWORDS.items():
            if needle in low and flag not in state.red_flags_detected:
                state.red_flags_detected.append(flag)
        if URINARY_RED_FLAG_PATTERN.search(low):
            urinary_flag = "Troubles urinaires / blocage possible"
            if urinary_flag not in state.red_flags_detected:
                state.red_flags_detected.append(urinary_flag)

        # Alimentation
        if any(
            k in low
            for k in (
                "croquettes",
                "pâtée",
                "patee",
                "ration ménagère",
                "ration menagere",
                "alimentation",
                "nourriture",
            )
        ):
            if state.diet_current is None:
                state.diet_current = text.strip()

    def _merge_extracted_dict(self, state: AnimalCaseState, data: dict) -> None:
        species = data.get("species")
        if isinstance(species, str) and species in ("cat", "dog") and state.species == "unknown":
            state.species = species  # type: ignore[assignment]

        if isinstance(data.get("breed"), str) and data["breed"].strip() and not state.breed:
            state.breed = data["breed"].strip()

        if (
            isinstance(data.get("age_description"), str)
            and data["age_description"].strip()
            and not state.age_description
        ):
            state.age_description = data["age_description"].strip()

        if isinstance(data.get("weight_kg"), (int, float)) and state.weight_kg is None:
            state.weight_kg = float(data["weight_kg"])

        if isinstance(data.get("recent_weight_loss"), bool) and state.recent_weight_loss is None:
            state.recent_weight_loss = data["recent_weight_loss"]

        appetite = data.get("appetite")
        if (
            isinstance(appetite, str)
            and appetite in ("normal", "reduced", "none", "increased")
            and state.appetite == "unknown"
        ):
            state.appetite = appetite  # type: ignore[assignment]

        hydration = data.get("hydration")
        if (
            isinstance(hydration, str)
            and hydration in ("normal", "reduced", "none", "increased")
            and state.hydration == "unknown"
        ):
            state.hydration = hydration  # type: ignore[assignment]

        energy = data.get("energy")
        if (
            isinstance(energy, str)
            and energy in ("active", "lethargic", "agitated")
            and state.energy == "unknown"
        ):
            state.energy = energy  # type: ignore[assignment]

        for sym in data.get("symptoms") or []:
            if isinstance(sym, str) and sym.strip() and sym.strip() not in state.symptoms:
                state.symptoms.append(sym.strip())

        if (
            isinstance(data.get("symptom_duration"), str)
            and data["symptom_duration"].strip()
            and not state.symptom_duration
        ):
            state.symptom_duration = data["symptom_duration"].strip()

        if (
            isinstance(data.get("symptom_evolution"), str)
            and data["symptom_evolution"].strip()
            and not state.symptom_evolution
        ):
            state.symptom_evolution = data["symptom_evolution"].strip()

        for rf in data.get("red_flags_detected") or []:
            if isinstance(rf, str) and rf.strip() and rf.strip() not in state.red_flags_detected:
                state.red_flags_detected.append(rf.strip())

        if isinstance(data.get("report_requested"), bool) and data["report_requested"]:
            state.report_requested = True


class InfoGatheringAgent:
    """Pose 1 à 2 questions courtes et bienveillantes (vouvoiement) pour compléter les éléments clés."""

    FIELD_QUESTIONS_FR: dict[str, str] = {
        "species": "S'agit-il d'un **chien** ou d'un **chat** ?",
        "symptoms": "Quels **symptômes** ou changements inhabituels observez-vous exactement ?",
        "appetite": "Comment est son **appétit** en ce moment — mange-t-il normalement, un peu moins, ou pas du tout ?",
        "hydration": "Comment s'hydrate-t-il : boit-il **normalement**, moins que d'habitude, ou davantage ?",
        "energy": "Quel est son **niveau d'énergie** : plutôt actif comme d'habitude, ou fatigué / abattu ?",
        "symptom_duration": "Depuis **combien de temps** ces signes sont-ils apparus et comment évoluent-ils ?",
        "age_description": "Quel est son **âge approximatif** ?",
        "weight_or_loss": "Connaissez-vous son **poids** actuel, ou avez-vous remarqué une **perte de poids récente** ?",
    }

    def __init__(self, llm_client: BaseLLMClient, max_questions: int = 2) -> None:
        self.llm_client = llm_client
        self.max_questions = max(1, min(max_questions, 2))

    def respond(
        self,
        state: AnimalCaseState,
        missing_fields: list[str],
        chunks: list[RetrievedChunk],
    ) -> str:
        selected = missing_fields[: self.max_questions]
        questions = [
            self.FIELD_QUESTIONS_FR[field]
            for field in selected
            if field in self.FIELD_QUESTIONS_FR
        ]
        if not questions:
            questions = [
                "Y a-t-il d'autres symptômes ou changements récents que vous souhaitez me préciser ?"
            ]

        if not isinstance(self.llm_client, MockOrRuleFallbackClient):
            rag_text, _ = _format_rag_context(chunks)
            alert_instruction = (
                f"Inclus à la fin ce rappel concis : {CONCISE_ALERT_REMINDER_FR}"
                if state.symptoms or state.red_flags_detected
                else ""
            )
            prompt = (
                f"{INFO_GATHERING_PROMPT}\n\n"
                f"Informations déjà connues :\n{_state_summary_for_prompt(state)}\n\n"
                f"Questions prioritaires à poser (1 à 2 maximum) :\n"
                + "\n".join(f"- {q}" for q in questions)
                + f"\n\nRepères vétérinaires utiles :\n{rag_text}\n\n"
                + alert_instruction
            )
            return self.llm_client.generate(
                prompt=prompt,
                system_prompt=SYSTEM_BASE_FR,
                temperature=0.15,
                max_tokens=160,
            )

        known_bits: list[str] = []
        if state.species in SPECIES_FR:
            known_bits.append(f"votre {SPECIES_FR[state.species]}")
        if state.symptoms:
            known_bits.append("symptômes signalés : " + ", ".join(state.symptoms))
        if state.appetite in APPETITE_FR:
            known_bits.append(f"appétit {APPETITE_FR[state.appetite]}")
        if state.hydration in HYDRATION_FR:
            known_bits.append(f"hydratation {HYDRATION_FR[state.hydration]}")
        if state.energy in ENERGY_FR:
            known_bits.append(f"énergie {ENERGY_FR[state.energy]}")

        intro = "Je prends bien note de vos indications"
        if known_bits:
            intro += f" ({', '.join(known_bits)})"
        intro += ". Pour mieux vous orienter sans vous faire répéter, pourriez-vous me préciser :"

        bullet_list = "\n".join(f"- {q}" for q in questions)
        parts = [intro, "", bullet_list]

        if state.symptoms or state.red_flags_detected:
            parts.extend(["", f"*{CONCISE_ALERT_REMINDER_FR}*"])

        return "\n".join(parts)


class SymptomTriageAgent:
    """Fournit une orientation de triage prudente ancrée sur les fiches de référence et les faits."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        self.llm_client = llm_client

    def respond(self, state: AnimalCaseState, chunks: list[RetrievedChunk]) -> str:
        rag_text, sources = _format_rag_context(chunks)

        if not isinstance(self.llm_client, MockOrRuleFallbackClient):
            prompt = (
                "Fournis une orientation vétérinaire prudente en français (avec vouvoiement) en "
                "t'appuyant STRICTEMENT sur les faits retenus et les repères ci-dessous.\n"
                "Structure attendue en Markdown : éléments retenus, niveau de vigilance et rappel "
                "concis des signes d'alerte, conseils pratiques issus des sources citées, et rappel "
                "qu'il ne s'agit pas d'un diagnostic.\n\n"
                f"Informations connues :\n{_state_summary_for_prompt(state)}\n\n"
                f"Repères vétérinaires de référence :\n{rag_text}\n"
                f"Sources : {', '.join(sources) if sources else 'aucune source spécifique'}"
            )
            return self.llm_client.generate(
                prompt=prompt,
                system_prompt=SYSTEM_BASE_FR,
                temperature=0.2,
                max_tokens=400,
            )

        species_label = SPECIES_FR.get(state.species, "animal")
        symptoms_str = ", ".join(state.symptoms) if state.symptoms else "non précisés"

        detail_bits = [f"symptômes ({symptoms_str})"]
        if state.appetite in APPETITE_FR:
            detail_bits.append(f"appétit {APPETITE_FR[state.appetite]}")
        if state.hydration in HYDRATION_FR:
            detail_bits.append(f"hydratation {HYDRATION_FR[state.hydration]}")
        if state.energy in ENERGY_FR:
            detail_bits.append(f"énergie {ENERGY_FR[state.energy]}")
        if state.symptom_duration:
            detail_bits.append(f"depuis {state.symptom_duration}")
        if state.symptom_evolution:
            detail_bits.append(f"évolution {state.symptom_evolution}")

        lines: list[str] = [
            f"### Orientation pour votre {species_label}",
            "**Éléments retenus :** " + ", ".join(detail_bits) + ".",
        ]

        if state.red_flags_detected:
            lines.append(
                "**⚠️ Signes d'alerte repérés :** "
                + ", ".join(state.red_flags_detected)
                + " — **une consultation vétérinaire urgente est recommandée.**"
            )

        lines.extend(["", "### Repères vétérinaires de référence", rag_text])
        if sources:
            lines.append("**Sources consultées :** " + ", ".join(sources))
        else:
            lines.append(
                "*Aucun repère spécifique supplémentaire n'est disponible pour cette situation.*"
            )

        lines.extend(
            [
                "",
                "### Prudence & prochaines étapes",
                "- Il s'agit d'une orientation générale et **non d'un diagnostic médical**.",
                f"- {CONCISE_ALERT_REMINDER_FR}",
                "- Souhaitez-vous que je prépare une **synthèse complète** ou souhaitez-vous ajouter d'autres précisions ?",
            ]
        )
        return "\n".join(lines)


class BreedIdentificationAgent:
    """Analyse les indices morphologiques, visuels et comportementaux pour orienter l'identification de race."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        self.llm_client = llm_client

    def respond(self, state: AnimalCaseState, chunks: list[RetrievedChunk]) -> str:
        rag_text, sources = _format_rag_context(chunks)
        obs_lines = [f"- {line}" for line in _format_observations_fr(state.image_observations)]
        if not obs_lines:
            obs_lines.append(
                "- Aucune photo lisible n'a encore été jointe ; ces pistes reposent uniquement sur votre description."
            )

        if not isinstance(self.llm_client, MockOrRuleFallbackClient):
            prompt = (
                "Réponds en français (avec vouvoiement) à la demande d'identification de race en "
                "t'appuyant STRICTEMENT sur les éléments visibles et les repères ci-dessous. "
                "Ne confirme jamais une race génétique avec certitude sur la seule base d'une photo.\n\n"
                f"Informations connues :\n{_state_summary_for_prompt(state)}\n\n"
                f"Éléments observés sur les photos :\n" + "\n".join(obs_lines) + "\n\n"
                f"Repères vétérinaires de référence :\n{rag_text}\n"
                f"Sources : {', '.join(sources) if sources else 'aucune source spécifique'}"
            )
            return self.llm_client.generate(
                prompt=prompt,
                system_prompt=SYSTEM_BASE_FR,
                temperature=0.2,
                max_tokens=360,
            )

        lines = [
            "### Pistes d'identification morphologique",
            "**Éléments observés et informations retenues :**",
            *obs_lines,
            "",
            "### Repères de référence",
            rag_text,
        ]
        if sources:
            lines.append("**Sources consultées :** " + ", ".join(sources))
        else:
            lines.append("*Aucune fiche de race spécifique n'est disponible pour confirmer une race.*")

        lines.extend(
            [
                "",
                "**Limite importante :** L'apparence visuelle seule ne permet qu'une hypothèse morphologique (notamment chez les animaux croisés ou à poil long). Un test génétique ou l'avis d'un vétérinaire reste nécessaire pour une certitude.",
            ]
        )
        return "\n".join(lines)


class NutritionAgent:
    """Fournit des repères nutritionnels généraux adaptés à l'espèce, au stade de vie et aux fiches."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        self.llm_client = llm_client

    def respond(self, state: AnimalCaseState, chunks: list[RetrievedChunk]) -> str:
        rag_text, sources = _format_rag_context(chunks)

        if not isinstance(self.llm_client, MockOrRuleFallbackClient):
            prompt = (
                "Fournis des repères nutritionnels généraux et prudents en français (avec vouvoiement) "
                "en t'appuyant STRICTEMENT sur les faits connus et les repères ci-dessous. "
                "N'invente pas de ration en grammes si l'état corporel ou la densité énergétique de l'aliment manquent.\n\n"
                f"Informations connues :\n{_state_summary_for_prompt(state)}\n\n"
                f"Repères vétérinaires de référence :\n{rag_text}\n"
                f"Sources : {', '.join(sources) if sources else 'aucune source spécifique'}"
            )
            return self.llm_client.generate(
                prompt=prompt,
                system_prompt=SYSTEM_BASE_FR,
                temperature=0.2,
                max_tokens=400,
            )

        species_label = SPECIES_FR.get(state.species, "chien ou chat")
        profile_bits: list[str] = []
        if state.age_description:
            profile_bits.append(f"âge : {state.age_description}")
        if state.weight_kg is not None:
            profile_bits.append(f"poids : {state.weight_kg:g} kg")
        if state.diet_current:
            profile_bits.append(f"alimentation actuelle : {state.diet_current}")

        profile_line = (
            ", ".join(profile_bits)
            if profile_bits
            else "âge, poids et alimentation habituelle à préciser si besoin"
        )

        lines = [
            f"### Repères nutritionnels généraux ({species_label})",
            f"**Profil pris en compte :** {profile_line}.",
            "",
            "### Repères vétérinaires de référence",
            rag_text,
        ]
        if sources:
            lines.append("**Sources consultées :** " + ", ".join(sources))
        else:
            lines.append("*Aucun repère nutritionnel spécifique supplémentaire n'est disponible.*")

        lines.extend(
            [
                "",
                "**Conseils de prudence :** Toute transition alimentaire (croquettes, pâtée, ration ménagère) doit idéalement être progressive et validée avec votre vétérinaire, surtout chez un animal jeune, âgé ou présentant des troubles digestifs.",
            ]
        )
        return "\n".join(lines)


class ReportGeneratorAgent:
    """Produit le rapport final structuré (FinalVetReport) en s'appuyant sur l'état et les fiches."""

    def __init__(self, llm_client: BaseLLMClient) -> None:
        self.llm_client = llm_client

    def generate_report(
        self, state: AnimalCaseState, chunks: list[RetrievedChunk]
    ) -> FinalVetReport:
        rag_text, sources = _format_rag_context(chunks)

        urgency: UrgencyLevel = "low"
        if state.red_flags_detected:
            urgency = "emergency"
        elif state.energy == "lethargic" and state.hydration in ("none", "reduced"):
            urgency = "high"
        elif state.symptoms or state.appetite in ("none", "reduced") or state.recent_weight_loss:
            urgency = "moderate"

        species_fr = {"dog": "Chien", "cat": "Chat"}.get(state.species, "Espèce non précisée")
        facts_parts = [f"Espèce : {species_fr}"]
        if state.breed:
            conf_fr = BREED_CONFIDENCE_FR.get(state.breed_confidence, "à confirmer")
            facts_parts.append(f"Race évoquée : {state.breed} ({conf_fr})")
        if state.age_description:
            facts_parts.append(f"Âge : {state.age_description}")
        if state.weight_kg is not None:
            facts_parts.append(f"Poids : {state.weight_kg:g} kg")
        if state.recent_weight_loss is True:
            facts_parts.append("Perte de poids récente : oui")
        elif state.recent_weight_loss is False:
            facts_parts.append("Perte de poids récente : non")
        if state.appetite in APPETITE_FR:
            facts_parts.append(f"Appétit : {APPETITE_FR[state.appetite]}")
        if state.hydration in HYDRATION_FR:
            facts_parts.append(f"Hydratation : {HYDRATION_FR[state.hydration]}")
        if state.energy in ENERGY_FR:
            facts_parts.append(f"Énergie : {ENERGY_FR[state.energy]}")
        facts_parts.append(
            "Symptômes : "
            + (", ".join(state.symptoms) if state.symptoms else "aucun symptôme signalé")
        )
        if state.symptom_duration:
            facts_parts.append(f"Durée : {state.symptom_duration}")
        if state.symptom_evolution:
            facts_parts.append(f"Évolution : {state.symptom_evolution}")
        if state.diet_current:
            facts_parts.append(f"Alimentation : {state.diet_current}")
        obs_lines = _format_observations_fr(state.image_observations)
        if obs_lines:
            facts_parts.append("Observations sur photos : " + " | ".join(obs_lines))

        hypotheses: list[str] = []
        if "vomissements" in state.symptoms or "diarrhée" in state.symptoms:
            hypotheses.append(
                "Troubles digestifs ponctuels, écart alimentaire/intolérance ou irritation gastro-intestinale (hypothèses générales à vérifier par un vétérinaire)."
            )
        if state.energy == "lethargic" or state.appetite in ("reduced", "none"):
            hypotheses.append(
                "Baisse de vitalité ou d'appétit pouvant traduire un inconfort, une douleur, une infection ou un déséquilibre métabolique."
            )
        if not hypotheses:
            hypotheses.append(
                "Les éléments recueillis appellent une observation attentive et une contextualisation clinique auprès d'un vétérinaire sans poser de diagnostic."
            )

        rag_summary = (
            rag_text
            if sources
            else "Aucune fiche de référence spécifique n'était disponible pour ce cas précis ; aucune information externe n'a été inventée."
        )

        care_steps = [
            "Maintenir un accès facile à de l'eau fraîche et propre, et surveiller la prise de boisson et les urines.",
            "Éviter tout changement brusque d'alimentation ou l'administration de médicaments humains sans avis vétérinaire.",
            "Noter l'heure et la fréquence de chaque épisode (vomissements, selles, toux, boiterie) pour faciliter la consultation.",
        ]

        red_flags = [
            "Difficulté à respirer, respiration rapide au repos ou halètement anormal.",
            "Abattement marqué / léthargie sévère, difficulté à se lever ou perte d'équilibre.",
            "Refus total d'eau ou d'alimentation prolongé, vomissements répétés ou sang dans les selles/vomissements/urines.",
            "Suspicion d'ingestion de substance toxique, traumatisme ou douleur aiguë.",
        ]
        if state.red_flags_detected:
            red_flags.insert(
                0, "Signes d'alerte déjà identifiés : " + ", ".join(state.red_flags_detected)
            )

        missing = state.missing_triage_fields()
        follow_ups = [
            InfoGatheringAgent.FIELD_QUESTIONS_FR[f]
            for f in missing[:2]
            if f in InfoGatheringAgent.FIELD_QUESTIONS_FR
        ]
        if not follow_ups:
            follow_ups.append("L'état de votre animal évolue-t-il depuis les dernières heures ?")

        if not isinstance(self.llm_client, MockOrRuleFallbackClient):
            compact_rag = rag_summary[:800]
            fallback_json = {
                "general_hypotheses": hypotheses[:3],
                "action_plan_and_care": care_steps[:3],
                "follow_up_questions": follow_ups[:2],
            }
            enriched = self.llm_client.generate_json(
                prompt=(
                    f"{FINAL_REPORT_PROMPT}\n"
                    "Sois très concis : chaque élément doit faire 1 phrase courte (15 mots max), "
                    "sans formule d'accueil ni bavardage.\n"
                    "Retourne UNIQUEMENT un objet JSON valide avec ces clés :\n"
                    '- "general_hypotheses": liste de 2 à 3 pistes non diagnostiques courtes\n'
                    '- "action_plan_and_care": liste de 3 conseils pratiques courts\n'
                    '- "follow_up_questions": liste de 1 à 2 questions courtes\n\n'
                    f"Faits retenus : {'; '.join(facts_parts)}\n"
                    f"Repères vétérinaires : {compact_rag}"
                ),
                system_prompt=SYSTEM_BASE_FR,
                fallback=fallback_json,
                max_tokens=280,
            )
            if isinstance(enriched.get("general_hypotheses"), list) and enriched["general_hypotheses"]:
                hypotheses = [str(x).strip() for x in enriched["general_hypotheses"] if str(x).strip()][:3]
            if isinstance(enriched.get("action_plan_and_care"), list) and enriched["action_plan_and_care"]:
                care_steps = [str(x).strip() for x in enriched["action_plan_and_care"] if str(x).strip()][:3]
            if isinstance(enriched.get("follow_up_questions"), list) and enriched["follow_up_questions"]:
                follow_ups = [str(x).strip() for x in enriched["follow_up_questions"] if str(x).strip()][:2]

        return FinalVetReport(
            urgency_level=urgency,
            animal_profile_and_facts=" — ".join(facts_parts),
            general_hypotheses=hypotheses,
            rag_references_summary=rag_summary,
            cited_sources=sources,
            action_plan_and_care=care_steps,
            emergency_red_flags=red_flags,
            follow_up_questions=follow_ups,
        )