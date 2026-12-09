"""Chargement et découpage des fiches documentaires Markdown/JSON avec métadonnées."""

from __future__ import annotations

import json
import re
from pathlib import Path

from virtualvet.rag.schemas import DocSpecies, DocTopic, DocumentChunk


def _parse_frontmatter_and_body(raw_text: str) -> tuple[dict[str, str], str]:
    """Parse un en-tête YAML-like simple entre '---' et '---' si présent."""
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", raw_text, flags=re.DOTALL)
    if not match:
        return {}, raw_text
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            meta[key.strip()] = val.strip().strip('"').strip("'")
    return meta, match.group(2)


def _chunk_text(text: str, max_chars: int = 650, overlap: int = 80) -> list[str]:
    """Découpe un texte en paragraphes/blocs d'environ max_chars caractères avec recouvrement."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(current) + len(para) + 2 <= max_chars:
            current = f"{current}\n\n{para}".strip()
        else:
            if current:
                chunks.append(current)
            if len(para) > max_chars:
                start = 0
                while start < len(para):
                    end = start + max_chars
                    chunks.append(para[start:end].strip())
                    start = max(end - overlap, start + 1)
                current = ""
            else:
                current = para

    if current:
        chunks.append(current)
    return chunks


def load_knowledge_base(kb_dir: Path) -> list[DocumentChunk]:
    """Charge tous les fichiers .md et .json d'un dossier de base documentaire."""
    if not kb_dir.exists() or not kb_dir.is_dir():
        return []

    chunks: list[DocumentChunk] = []
    files = sorted(list(kb_dir.glob("*.md")) + list(kb_dir.glob("*.json")))

    for file_path in files:
        if file_path.suffix == ".md":
            raw = file_path.read_text(encoding="utf-8")
            meta, body = _parse_frontmatter_and_body(raw)
            species: DocSpecies = meta.get("species", "both")  # type: ignore[assignment]
            topic: DocTopic = meta.get("topic", "general")  # type: ignore[assignment]
            title = meta.get("title", file_path.stem.replace("_", " ").title())
            parts = _chunk_text(body)
            for idx, part in enumerate(parts):
                chunks.append(
                    DocumentChunk(
                        chunk_id=f"{file_path.stem}#c{idx}",
                        content=part,
                        species=species if species in ("cat", "dog", "both") else "both",
                        topic=topic if topic in ("triage", "nutrition", "breeds", "red_flags", "general") else "general",
                        source=file_path.name,
                        title=title,
                        metadata=meta,
                    )
                )
        elif file_path.suffix == ".json":
            try:
                payload = json.loads(file_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            items = payload if isinstance(payload, list) else [payload]
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    continue

                # Supporte "text" (votre format) ou "content" (format alternatif)
                raw_content = item.get("text") or item.get("content")
                if not raw_content:
                    continue

                # Récupère les métadonnées imbriquées sous "metadata" ou à la racine
                nested_meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else {}
                species = nested_meta.get("species") or item.get("species", "both")
                topic = nested_meta.get("topic") or item.get("topic", "general")
                title = nested_meta.get("title") or item.get("title", file_path.stem)
                source = nested_meta.get("source") or item.get("source", file_path.name)
                chunk_id = str(item.get("id") or f"{file_path.stem}#j{idx}")

                # Conserve toutes les métadonnées (dont reviewed_on) en chaînes de caractères
                extra_meta = {
                    str(k): str(v)
                    for k, v in nested_meta.items()
                    if v is not None
                }

                # Découpe en chunks si le texte dépasse max_chars, sinon garde tel quel
                parts = _chunk_text(str(raw_content).strip())
                for part_idx, part in enumerate(parts):
                    final_id = chunk_id if len(parts) == 1 else f"{chunk_id}#c{part_idx}"
                    chunks.append(
                        DocumentChunk(
                            chunk_id=final_id,
                            content=part,
                            species=species if species in ("cat", "dog", "both") else "both",
                            topic=(
                                topic
                                if topic in ("triage", "nutrition", "breeds", "red_flags", "general")
                                else "general"
                            ),
                            source=str(source),
                            title=str(title),
                            metadata=extra_meta,
                        )
                    )

    return chunks