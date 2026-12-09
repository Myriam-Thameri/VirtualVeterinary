"""Schémas pour les documents et chunks récupérés par le RAG."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

DocSpecies = Literal["cat", "dog", "both"]
DocTopic = Literal["triage", "nutrition", "breeds", "red_flags", "general"]


class DocumentChunk(BaseModel):
    """Unité documentaire indexée avec métadonnées."""

    chunk_id: str
    content: str
    species: DocSpecies = "both"
    topic: DocTopic = "general"
    source: str
    title: str
    metadata: dict[str, str] = Field(default_factory=dict)


class RetrievedChunk(BaseModel):
    """Chunk retourné par le retriever avec son score de pertinence."""

    chunk: DocumentChunk
    score: float