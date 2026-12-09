"""Configuration centralisée de VirtualVet."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class VirtualVetConfig(BaseSettings):
    """Paramètres d'exécution, backends LLM, RAG, Vision et API HTTP."""

    model_config = SettingsConfigDict(
        env_prefix="VIRTUALVET_",
        env_file=".env",
        extra="ignore",
    )

    # Backend LLM : "mock" | "openai_compatible" | "hf_local"
    llm_backend: Literal["mock", "openai_compatible", "hf_local"] = "mock"

    # Paramètres client OpenAI-compatible (vLLM, Ollama, LM Studio, API)
    openai_base_url: str = "http://localhost:11434/v1"
    openai_api_key: str = "EMPTY"
    openai_model: str = "mistral:7b-instruct-q4_K_M"
    openai_timeout_s: float = 90.0
    llm_num_ctx: int = 1536
    llm_stream: bool = False

    # Paramètres modèle local Hugging Face + adaptateur LoRA/QLoRA (PEFT)
    hf_base_model_id: str = "mistralai/Mistral-7B-Instruct-v0.3"
    hf_lora_adapter_path: str | None = None
    hf_device_map: str = "auto"
    hf_load_in_4bit: bool = True
    hf_max_new_tokens: int = 300
    hf_temperature: float = 0.2

    # Backend RAG : "tfidf" | "chroma"
    rag_backend: Literal["tfidf", "chroma"] = "tfidf"
    knowledge_base_dir: Path = Field(default=PROJECT_ROOT / "data" / "knowledge_base")
    chroma_persist_dir: Path = Field(default=PROJECT_ROOT / ".chroma_db")
    chroma_collection_name: str = "virtualvet_kb"
    rag_top_k: int = 4

    # Seuils métier
    max_missing_slots_per_turn: int = 2

    # Backend Vision : "heuristic" | "moondream2"
    vision_backend: Literal["heuristic", "moondream2"] = "moondream2"
    moondream_model_id: str = "vikhyatk/moondream2"
    moondream_revision: str = "2025-06-21"
    moondream_device: str = "cuda"
    moondream_unload_after_use: bool = True

    # Reformulation Ollama utilisée par Moondream2Runner
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "mistral:7b-instruct-q4_K_M"
    ollama_timeout_s: float = 25.0

    # Paramètres API HTTP FastAPI
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ]
    )
    max_images_per_request: int = 5
    max_image_bytes: int = 5 * 1024 * 1024
    max_message_chars: int = 4000
    session_ttl_s: float = 3600.0


def get_config() -> VirtualVetConfig:
    """Retourne une instance de configuration."""
    return VirtualVetConfig()
