"""Retrievers RAG : implémentation légère locale TF-IDF et implémentation ChromaDB optionnelle."""

from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from collections import Counter
from pathlib import Path
from typing import Any

from virtualvet.config import VirtualVetConfig
from virtualvet.rag.ingest import load_knowledge_base
from virtualvet.rag.schemas import DocumentChunk, RetrievedChunk
from virtualvet.schemas import AnimalCaseState, RouteName


def _tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-zàâäéèêëîïôöùûüç0-9]+", text.lower()) if len(t) > 1]


class BaseRetriever(ABC):
    """Interface abstraite pour la recherche documentaire."""

    @abstractmethod
    def retrieve(
        self,
        query: str,
        species: str | None = None,
        topics: list[str] | None = None,
        top_k: int = 4,
    ) -> list[RetrievedChunk]:
        """Retourne les chunks les plus pertinents après filtrage optionnel."""

    def retrieve_for_state(
        self,
        state: AnimalCaseState,
        route: RouteName,
        topics: list[str] | None = None,
        extra_query: str = "",
        top_k: int = 4,
    ) -> list[RetrievedChunk]:
        """Construit une requête pilotée par AnimalCaseState et la route choisie."""
        query_parts: list[str] = [route.replace("_", " ")]
        if state.species != "unknown":
            query_parts.append("chien" if state.species == "dog" else "chat")
        if state.breed:
            query_parts.append(state.breed)
        if state.age_description:
            query_parts.append(state.age_description)
        if state.appetite != "unknown":
            query_parts.append(f"appetit {state.appetite}")
        if state.hydration != "unknown":
            query_parts.append(f"hydratation eau {state.hydration}")
        if state.energy != "unknown":
            query_parts.append(f"energie {state.energy}")
        if state.symptoms:
            query_parts.extend(state.symptoms)
        if state.red_flags_detected:
            query_parts.extend(state.red_flags_detected)
        for obs in state.image_observations:
            query_parts.extend(obs.breed_hints)
            query_parts.extend(obs.visible_signs)
        if extra_query:
            query_parts.append(extra_query)

        query = " ".join(query_parts).strip()
        species_filter = state.species if state.species in ("cat", "dog") else None
        return self.retrieve(query=query, species=species_filter, topics=topics, top_k=top_k)


class InMemoryTfIdfRetriever(BaseRetriever):
    """Retriever local léger sans dépendance externe (TF-IDF cosinus + boost métadonnées)."""

    def __init__(self, chunks: list[DocumentChunk]) -> None:
        self.chunks = chunks
        self._doc_term_freqs: list[Counter[str]] = []
        self._doc_lengths: list[int] = []
        self._idf: dict[str, float] = {}
        self._build_index()

    def _build_index(self) -> None:
        n_docs = len(self.chunks)
        if n_docs == 0:
            return
        df: Counter[str] = Counter()
        for chunk in self.chunks:
            tokens = _tokenize(f"{chunk.title} {chunk.topic} {chunk.content}")
            tf = Counter(tokens)
            self._doc_term_freqs.append(tf)
            self._doc_lengths.append(sum(tf.values()))
            for term in tf:
                df[term] += 1

        self._idf = {
            term: math.log((1.0 + n_docs) / (1.0 + count)) + 1.0
            for term, count in df.items()
        }

    def _matches_filters(
        self, chunk: DocumentChunk, species: str | None, topics: list[str] | None
    ) -> bool:
        if species in ("cat", "dog"):
            if chunk.species not in (species, "both"):
                return False
        if topics:
            if chunk.topic not in topics and chunk.topic != "general":
                return False
        return True

    def retrieve(
        self,
        query: str,
        species: str | None = None,
        topics: list[str] | None = None,
        top_k: int = 4,
    ) -> list[RetrievedChunk]:
        if not self.chunks:
            return []

        filtered_indices = [
            i for i, ch in enumerate(self.chunks) if self._matches_filters(ch, species, topics)
        ]
        # Si le filtre est trop restrictif et ne retourne rien, élargit au filtre espèce seul
        if not filtered_indices and species in ("cat", "dog"):
            filtered_indices = [
                i for i, ch in enumerate(self.chunks) if ch.species in (species, "both")
            ]
        if not filtered_indices:
            filtered_indices = list(range(len(self.chunks)))

        q_tokens = _tokenize(query)
        if not q_tokens:
            return [
                RetrievedChunk(chunk=self.chunks[i], score=0.1)
                for i in filtered_indices[:top_k]
            ]

        q_tf = Counter(q_tokens)
        q_weights: dict[str, float] = {
            term: (1.0 + math.log(count)) * self._idf.get(term, 1.0)
            for term, count in q_tf.items()
        }
        q_norm = math.sqrt(sum(w * w for w in q_weights.values())) or 1.0

        scored: list[RetrievedChunk] = []
        for idx in filtered_indices:
            chunk = self.chunks[idx]
            tf = self._doc_term_freqs[idx]
            length = max(self._doc_lengths[idx], 1)

            dot = 0.0
            d_norm_sq = 0.0
            for term, freq in tf.items():
                idf = self._idf.get(term, 1.0)
                d_w = (freq / length) * 10.0 * idf
                d_norm_sq += d_w * d_w
                if term in q_weights:
                    dot += q_weights[term] * d_w

            d_norm = math.sqrt(d_norm_sq) or 1.0
            score = dot / (q_norm * d_norm)

            # Léger bonus si l'espèce correspond exactement (plutôt que "both")
            if species in ("cat", "dog") and chunk.species == species:
                score += 0.05
            if topics and chunk.topic in topics:
                score += 0.08

            scored.append(RetrievedChunk(chunk=chunk, score=round(score, 4)))

        scored.sort(key=lambda item: item.score, reverse=True)
        return scored[:top_k]


class ChromaVectorRetriever(BaseRetriever):
    """Implémentation ChromaDB (activable via VIRTUALVET_RAG_BACKEND=chroma)."""

    def __init__(
        self,
        chunks: list[DocumentChunk],
        persist_dir: Path,
        collection_name: str,
        embedding_function: Any | None = None,
    ) -> None:
        try:
            import chromadb
        except ImportError as exc:
            raise RuntimeError(
                "Installez l'extra 'chroma' (`pip install -e '.[chroma]'`) pour utiliser ChromaVectorRetriever."
            ) from exc

        persist_dir.mkdir(parents=True, exist_ok=True)
        client = chromadb.PersistentClient(path=str(persist_dir))
        kwargs: dict[str, Any] = {"name": collection_name}
        if embedding_function is not None:
            kwargs["embedding_function"] = embedding_function
        self.collection = client.get_or_create_collection(**kwargs)

        if chunks:
            self._sync_chunks(chunks)

    def _sync_chunks(self, chunks: list[DocumentChunk]) -> None:
        """Synchronise la collection Chroma avec les chunks actuels (ajout/mise à jour)."""
        desired_ids = {c.chunk_id for c in chunks}
        existing_ids = set(self.collection.get(include=[])["ids"])
        stale_ids = list(existing_ids - desired_ids)
        if stale_ids:
            self.collection.delete(ids=stale_ids)

        metadatas: list[dict[str, str]] = []
        for c in chunks:
            meta = {str(k): str(v) for k, v in c.metadata.items()}
            meta.update(
                {
                    "species": c.species,
                    "topic": c.topic,
                    "source": c.source,
                    "title": c.title,
                }
            )
            metadatas.append(meta)

        self.collection.upsert(
            ids=[c.chunk_id for c in chunks],
            documents=[c.content for c in chunks],
            metadatas=metadatas,
        )

    @staticmethod
    def _build_where(species: str | None, topics: list[str] | None) -> dict[str, Any] | None:
        where_clauses: list[dict[str, Any]] = []
        if species in ("cat", "dog"):
            where_clauses.append({"species": {"$in": [species, "both"]}})
        if topics:
            where_clauses.append({"topic": {"$in": list(set(topics + ["general"]))}})

        if len(where_clauses) == 1:
            return where_clauses[0]
        if len(where_clauses) > 1:
            return {"$and": where_clauses}
        return None

    def _query_once(
        self, query: str, n_results: int, where_filter: dict[str, Any] | None
    ) -> list[RetrievedChunk]:
        res = self.collection.query(
            query_texts=[query],
            n_results=n_results,
            where=where_filter,
        )
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        ids = res.get("ids", [[]])[0]
        distances = res.get("distances", [[]])[0]

        results: list[RetrievedChunk] = []
        for cid, doc, meta, dist in zip(ids, docs, metas, distances):
            meta_dict = dict(meta or {})
            score = round(1.0 / (1.0 + float(dist)), 4)
            reserved = {"species", "topic", "source", "title"}
            extra_meta = {
                str(k): str(v) for k, v in meta_dict.items() if k not in reserved and v is not None
            }
            results.append(
                RetrievedChunk(
                    chunk=DocumentChunk(
                        chunk_id=cid,
                        content=doc,
                        species=meta_dict.get("species", "both"),  # type: ignore[arg-type]
                        topic=meta_dict.get("topic", "general"),  # type: ignore[arg-type]
                        source=meta_dict.get("source", "chroma"),
                        title=meta_dict.get("title", cid),
                        metadata=extra_meta,
                    ),
                    score=score,
                )
            )
        return results

    def retrieve(
        self,
        query: str,
        species: str | None = None,
        topics: list[str] | None = None,
        top_k: int = 4,
    ) -> list[RetrievedChunk]:
        total = self.collection.count()
        if total == 0:
            return []

        n_results = max(1, min(top_k, total))
        effective_query = query.strip() or "orientation générale chien chat"

        # 1. Requête filtrée (espèce + topics)
        where_filter = self._build_where(species, topics)
        results = self._query_once(effective_query, n_results, where_filter)

        # 2. Relâchement au filtre espèce seul si vide
        if not results and species in ("cat", "dog") and topics:
            results = self._query_once(
                effective_query, n_results, self._build_where(species, None)
            )

        # 3. Relâchement complet si toujours vide
        if not results and where_filter is not None:
            results = self._query_once(effective_query, n_results, None)

        return results


def build_retriever(config: VirtualVetConfig) -> BaseRetriever:
    """Charge la base documentaire et instancie le retriever configuré."""
    chunks = load_knowledge_base(config.knowledge_base_dir)
    if config.rag_backend == "chroma":
        return ChromaVectorRetriever(
            chunks=chunks,
            persist_dir=config.chroma_persist_dir,
            collection_name=config.chroma_collection_name,
        )
    return InMemoryTfIdfRetriever(chunks=chunks)
