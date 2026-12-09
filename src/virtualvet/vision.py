"""Module d'analyse d'images pour VirtualVet (Moondream2 + repli local)."""

from __future__ import annotations

import gc
import io
import json
import logging
import urllib.error
import urllib.request
import warnings
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

from virtualvet.config import VirtualVetConfig, get_config
from virtualvet.schemas import ImageObservation

logger = logging.getLogger(__name__)


class BaseVisionClient(ABC):
    """Interface commune pour tout module d'analyse d'images."""

    @abstractmethod
    def analyze_images(self, image_paths: list[str]) -> list[ImageObservation]:
        """Analyse une liste de chemins d'images locaux."""

    @abstractmethod
    def analyze_image_bytes(self, items: list[tuple[str, bytes]]) -> list[ImageObservation]:
        """Analyse une liste d'images en mémoire (nom, octets)."""


class Moondream2Runner:
    """Charge et exécute vikhyatk/moondream2, avec reformulation optionnelle en français."""

    def __init__(
        self,
        config: VirtualVetConfig,
        reformulate_with_ollama: bool = True,
    ) -> None:
        self.model_id = config.moondream_model_id
        self.revision = config.moondream_revision
        self.requested_device = config.moondream_device
        self.unload_after_use = config.moondream_unload_after_use
        self.reformulate_with_ollama = reformulate_with_ollama
        self.ollama_base_url = config.ollama_base_url.rstrip("/")
        self.ollama_model = config.ollama_model
        self.ollama_timeout = float(config.ollama_timeout_s)
        self.ollama_num_ctx = min(int(config.llm_num_ctx), 2048)

        self._model: Any = None
        self._tokenizer: Any = None
        self._device: str = "cpu"
        self._loaded = False

    def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        try:
            import torch
            from transformers import AutoModelForCausalLM, AutoTokenizer
        except ImportError as exc:
            raise RuntimeError(
                "Installez `torch`, `transformers`, `timm` et `einops` pour utiliser Moondream2."
            ) from exc

        use_cuda = str(self.requested_device).startswith("cuda") and torch.cuda.is_available()
        self._device = "cuda" if use_cuda else "cpu"
        dtype = torch.float16 if use_cuda else torch.float32

        kwargs: dict[str, Any] = {"trust_remote_code": True}
        if self.revision:
            kwargs["revision"] = self.revision

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self._tokenizer = AutoTokenizer.from_pretrained(self.model_id, **kwargs)
            try:
                self._model = (
                    AutoModelForCausalLM.from_pretrained(
                        self.model_id,
                        dtype=dtype,
                        **kwargs,
                    )
                    .to(self._device)
                    .eval()
                )
            except TypeError:
                self._model = (
                    AutoModelForCausalLM.from_pretrained(
                        self.model_id,
                        torch_dtype=dtype,
                        **kwargs,
                    )
                    .to(self._device)
                    .eval()
                )

        self._loaded = True

    def unload(self) -> None:
        """Libère Moondream2 de la VRAM/RAM après inférence (utile sur GPU 4 Go)."""
        self._model = None
        self._tokenizer = None
        self._loaded = False
        gc.collect()
        try:
            import torch

            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    def _reformulate_french_via_ollama(self, raw_english_text: str, species_hint: str) -> str:
        """Traduit et reformule brièvement en français objectif via Ollama."""
        species_label = {"cat": "chat", "dog": "chien"}.get(species_hint, "animal")
        prompt = (
            f"Reformule en français clair, sobre et factuel (2 phrases max) cette observation "
            f"concernant un {species_label}, sans diagnostic ni détail inventé :\n"
            f"{raw_english_text}"
        )

        payload = json.dumps(
            {
                "model": self.ollama_model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.1,
                    "num_ctx": self.ollama_num_ctx,
                    "num_predict": 120,
                },
            }
        ).encode("utf-8")

        request = urllib.request.Request(
            f"{self.ollama_base_url}/api/generate",
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        try:
            with urllib.request.urlopen(request, timeout=self.ollama_timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
                reformulated = str(body.get("response") or "").strip()
                return reformulated if reformulated else raw_english_text
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            logger.warning(
                "Reformulation Ollama (%s) indisponible, conservation de la sortie brute : %s",
                self.ollama_model,
                exc,
            )
            return raw_english_text

    def describe_image(self, image: Image.Image) -> dict[str, Any]:
        """Extrait une description visuelle via Moondream2 puis la passe en français."""
        import torch

        prompt = (
            "Describe objectively in 2-3 short sentences what is visible in this photo: "
            "species (cat, dog, or other), coat color/pattern, posture, any visible skin redness, "
            "lesions, wounds, discharge, or swelling, and visibility limits."
        )

        try:
            self._ensure_loaded()
            with warnings.catch_warnings(), torch.no_grad():
                warnings.simplefilter("ignore")
                enc_image = self._model.encode_image(image)
                if hasattr(self._model, "query"):
                    result = self._model.query(enc_image, prompt)
                    raw_text = result["answer"] if isinstance(result, dict) else result
                else:
                    raw_text = self._model.answer_question(enc_image, prompt, self._tokenizer)
        finally:
            if self.unload_after_use:
                self.unload()

        raw_summary = str(raw_text).strip()
        if not raw_summary:
            raise RuntimeError("Moondream2 a retourné une réponse vide.")

        low = raw_summary.lower()
        if any(tok in low for tok in ("cat", "kitten", "feline", "chat", "chaton")):
            species_hint = "cat"
        elif any(tok in low for tok in ("dog", "puppy", "canine", "chien", "chiot")):
            species_hint = "dog"
        else:
            species_hint = "unknown"

        summary_fr = (
            self._reformulate_french_via_ollama(raw_summary, species_hint)
            if self.reformulate_with_ollama
            else raw_summary
        )

        return {
            "species_hint": species_hint,
            "breed_hints": [],
            "morphology_notes": [],
            "visible_signs": [summary_fr],
            "visibility_limits": [],
            "summary_fr": summary_fr,
        }


class ImageAnalyzer(BaseVisionClient):
    """Analyse une ou plusieurs images (fichiers ou octets en mémoire) et produit des ImageObservation."""

    def __init__(
        self,
        config: VirtualVetConfig | None = None,
        reformulate_with_ollama: bool = True,
    ) -> None:
        self.config = config or get_config()
        backend = self.config.vision_backend
        self._moondream: Moondream2Runner | None = (
            Moondream2Runner(self.config, reformulate_with_ollama=reformulate_with_ollama)
            if backend in ("moondream2", "hf_local")
            else None
        )

    def analyze_images(self, image_paths: list[str]) -> list[ImageObservation]:
        return [self._analyze_single_path(raw_path) for raw_path in image_paths]

    def analyze_image_bytes(self, items: list[tuple[str, bytes]]) -> list[ImageObservation]:
        """Analyse une liste de couples (nom_fichier, octets) sans écriture disque."""
        return [self._analyze_single_bytes(name, data) for name, data in items]

    def _analyze_single_path(self, raw_path: str) -> ImageObservation:
        path = Path(raw_path).expanduser()
        if not path.exists() or not path.is_file():
            return ImageObservation(
                image_path=raw_path,
                is_readable=False,
                visibility_limitations=[f"Fichier introuvable ou inaccessible : {raw_path}"],
                summary_fr="Image non analysée car le fichier est introuvable.",
            )

        try:
            with Image.open(path) as img:
                rgb = img.convert("RGB").copy()
        except Exception as exc:
            return ImageObservation(
                image_path=raw_path,
                is_readable=False,
                visibility_limitations=[f"Impossible de lire l'image ({exc})"],
                summary_fr="Image illisible ou corrompue.",
            )

        return self._analyze_pil_image(label=str(path), display_name=path.name, rgb=rgb)

    def _analyze_single_bytes(self, name: str, data: bytes) -> ImageObservation:
        safe_name = Path(name).name or "image"
        try:
            with Image.open(io.BytesIO(data)) as img:
                rgb = img.convert("RGB").copy()
        except Exception as exc:
            return ImageObservation(
                image_path=safe_name,
                is_readable=False,
                visibility_limitations=[f"Impossible de lire l'image ({exc})"],
                summary_fr="Image illisible ou corrompue.",
            )

        return self._analyze_pil_image(label=safe_name, display_name=safe_name, rgb=rgb)

    def _analyze_pil_image(
        self, label: str, display_name: str, rgb: Image.Image
    ) -> ImageObservation:
        stat = ImageStat.Stat(rgb)
        mean_luma = sum(stat.mean) / 3.0

        limitations: list[str] = []
        if mean_luma < 45:
            limitations.append(
                "Luminosité faible / image sombre : pelage, yeux ou posture partiellement lisibles."
            )
        elif mean_luma > 235:
            limitations.append(
                "Image surexposée pouvant atténuer les nuances de pelage ou d'inflammation."
            )
        limitations.append("Les éléments hors cadre, flous ou non palpables ne peuvent être évalués.")

        if self._moondream is not None:
            try:
                info = self._moondream.describe_image(rgb)
                species_hint = info.get("species_hint", "unknown")
                if species_hint not in ("cat", "dog", "unknown"):
                    species_hint = "unknown"

                summary = str(info.get("summary_fr") or "").strip()
                return ImageObservation(
                    image_path=label,
                    is_readable=True,
                    visibility_limitations=limitations,
                    species_hint=species_hint,  # type: ignore[arg-type]
                    breed_hints=[],
                    morphology_notes=[],
                    visible_signs=[summary],
                    summary_fr=summary,
                )
            except Exception as exc:
                logger.warning("Repli sur l'analyse locale pour %s : %s", label, exc)
                limitations.append(
                    "Analyse visuelle avancée indisponible ; contrôle local de luminosité appliqué."
                )

        return ImageObservation(
            image_path=label,
            is_readable=True,
            visibility_limitations=limitations,
            morphology_notes=[],
            summary_fr=(
                f"Image '{display_name}' analysée en mode local. "
                f"Limites : {'; '.join(limitations)}."
            ),
        )


def create_vision(config: VirtualVetConfig | None = None) -> ImageAnalyzer:
    return ImageAnalyzer(config=config or get_config())