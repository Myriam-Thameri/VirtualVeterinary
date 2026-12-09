"""Serveur HTTP FastAPI pour VirtualVet (contrat compatible avec le frontend React/Vite)."""

from __future__ import annotations

import io
import json
import logging
from contextlib import asynccontextmanager
from typing import Any

import httpx
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from virtualvet.config import VirtualVetConfig, get_config
from virtualvet.llm_client import LLMBackendError, LLMTimeoutError
from virtualvet.schemas import RouteName
from virtualvet.session import SessionManager

logger = logging.getLogger(__name__)

ALLOWED_IMAGE_MIMES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
ALLOWED_PIL_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}


class ChatMeta(BaseModel):
    """Métadonnées retournées avec chaque réponse conversationnelle."""

    route: RouteName
    urgency_flag: bool = False
    sources: list[str] = Field(default_factory=list)
    species: str = "unknown"
    symptoms: list[str] = Field(default_factory=list)


class ChatResponse(BaseModel):
    """Réponse JSON de POST /chat attendue par le frontend."""

    reply: str
    conversation_id: str
    meta: ChatMeta


class HealthResponse(BaseModel):
    """État de santé du backend VirtualVet."""

    status: str = "ok"
    llm_backend: str
    vision_backend: str
    rag_backend: str
    active_sessions: int
    cuda_available: bool
    ollama_reachable: bool | None = None


class ErrorResponse(BaseModel):
    """Format d'erreur JSON normalisé pour le frontend."""

    detail: str


def _parse_history(raw_history: str) -> list[dict[str, Any]]:
    if not raw_history or not raw_history.strip():
        return []
    try:
        parsed = json.loads(raw_history)
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=400,
            detail="Le champ 'history' doit contenir un JSON valide.",
        ) from exc

    if not isinstance(parsed, list):
        raise HTTPException(
            status_code=400,
            detail="Le champ 'history' doit être une liste JSON de messages.",
        )

    cleaned: list[dict[str, Any]] = []
    for item in parsed[-20:]:
        if not isinstance(item, dict):
            raise HTTPException(
                status_code=400,
                detail="Chaque entrée de 'history' doit être un objet {role, content}.",
            )
        role = item.get("role")
        content = item.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            raise HTTPException(
                status_code=400,
                detail="Chaque entrée de 'history' doit contenir 'role' (user/assistant) et 'content' (texte).",
            )
        cleaned.append({"role": role, "content": content})
    return cleaned


async def _read_and_validate_images(
    files: list[UploadFile], config: VirtualVetConfig
) -> list[tuple[str, bytes]]:
    if len(files) > config.max_images_per_request:
        raise HTTPException(
            status_code=400,
            detail=f"Vous pouvez joindre au maximum {config.max_images_per_request} images.",
        )

    validated: list[tuple[str, bytes]] = []
    for upload in files:
        content_type = (upload.content_type or "").lower().split(";")[0].strip()
        if content_type and content_type not in ALLOWED_IMAGE_MIMES:
            raise HTTPException(
                status_code=415,
                detail=f"Format de fichier non pris en charge ({content_type}). Formats acceptés : JPEG, PNG, WebP, GIF.",
            )

        data = await upload.read(config.max_image_bytes + 1)
        if len(data) > config.max_image_bytes:
            max_mb = config.max_image_bytes // (1024 * 1024)
            raise HTTPException(
                status_code=413,
                detail=f"Fichier trop volumineux ({max_mb} Mo maximum par image).",
            )
        if not data:
            raise HTTPException(
                status_code=400,
                detail="Un fichier image envoyé est vide.",
            )

        try:
            with Image.open(io.BytesIO(data)) as img:
                img.verify()
                fmt = (img.format or "").upper()
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            raise HTTPException(
                status_code=415,
                detail="Le fichier image est corrompu ou son format n'est pas reconnu.",
            ) from exc

        if fmt not in ALLOWED_PIL_FORMATS:
            raise HTTPException(
                status_code=415,
                detail=f"Format d'image non pris en charge ({fmt}).",
            )

        validated.append((upload.filename or "image.jpg", data))
    return validated


def _check_cuda_available() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _check_ollama_reachable(base_url: str) -> bool:
    try:
        resp = httpx.get(f"{base_url.rstrip('/')}/api/tags", timeout=1.5)
        return resp.status_code == 200
    except Exception:
        return False


def create_app(
    config: VirtualVetConfig | None = None,
    session_manager: SessionManager | None = None,
) -> FastAPI:
    """Construit et configure l'application FastAPI VirtualVet."""
    cfg = config or get_config()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI):
        if getattr(app_instance.state, "session_manager", None) is None:
            app_instance.state.session_manager = SessionManager(config=cfg)
        yield

    app = FastAPI(
        title="VirtualVet API",
        version="0.1.0",
        description="API multimodale de triage et d'accompagnement vétérinaire en français.",
        lifespan=lifespan,
    )
    app.state.config = cfg
    if session_manager is not None:
        app.state.session_manager = session_manager

    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
    )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        msgs = [str(err.get("msg", "Champ invalide")) for err in exc.errors()]
        detail = "; ".join(msgs) if msgs else "Données invalides envoyées au serveur."
        return JSONResponse(status_code=422, content={"detail": detail})

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc.detail)})

    @app.exception_handler(LLMTimeoutError)
    async def llm_timeout_handler(request: Request, exc: LLMTimeoutError) -> JSONResponse:
        logger.warning("Timeout backend IA: %s", exc)
        return JSONResponse(
            status_code=504,
            content={"detail": "Le modèle IA a mis trop de temps à répondre."},
        )

    @app.exception_handler(LLMBackendError)
    async def llm_backend_handler(request: Request, exc: LLMBackendError) -> JSONResponse:
        logger.error("Erreur backend IA: %s", exc)
        return JSONResponse(
            status_code=502,
            content={"detail": "Le service IA est momentanément indisponible."},
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception("Erreur interne non gérée sur %s", request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "Une erreur interne est survenue lors du traitement de la demande."},
        )

    @app.get("/health", response_model=HealthResponse)
    async def health(request: Request) -> HealthResponse:
        mgr : SessionManager = request.app.state.session_manager
        ollama_ok: bool | None = None
        if cfg.llm_backend == "openai_compatible":
            ollama_ok = await run_in_threadpool(_check_ollama_reachable, cfg.ollama_base_url)
        return HealthResponse(
            status="ok",
            llm_backend=cfg.llm_backend,
            vision_backend=cfg.vision_backend,
            rag_backend=cfg.rag_backend,
            active_sessions=mgr.active_count(),
            cuda_available=_check_cuda_available(),
            ollama_reachable=ollama_ok,
        )

    @app.post(
        "/chat",
        response_model=ChatResponse,
        responses={
            400: {"model": ErrorResponse},
            413: {"model": ErrorResponse},
            415: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            502: {"model": ErrorResponse},
            504: {"model": ErrorResponse},
        },
    )
    async def chat(
        request: Request,
        message: str = Form(default=""),
        history: str = Form(default="[]"),
        conversation_id: str | None = Form(default=None),
        stream: bool = Form(default=False),
        images: list[UploadFile] = File(default=[]),
    ):
        cleaned_message = message.strip()
        if len(cleaned_message) > cfg.max_message_chars:
            raise HTTPException(
                status_code=400,
                detail=f"Le message dépasse la limite autorisée de {cfg.max_message_chars} caractères.",
            )

        parsed_history = _parse_history(history)
        validated_images = await _read_and_validate_images(images, cfg)

        if not cleaned_message and not validated_images:
            raise HTTPException(
                status_code=400,
                detail="Veuillez saisir un message ou joindre au moins une image.",
            )

        mgr: SessionManager = request.app.state.session_manager
        conv_id, session = mgr.get_or_create(
            conversation_id=conversation_id,
            raw_history=parsed_history,
        )

        # Verrou d'inférence partagé pour garantir la séquencialité stricte Vision -> LLM sur 4 Go de VRAM.
        def _run_turn():
            with mgr.inference_lock:
                with session.lock:
                    return session.send_message(
                        text=cleaned_message,
                        image_bytes=validated_images,
                    )

        result = await run_in_threadpool(_run_turn)
        sources = sorted({rc.chunk.source for rc in result.retrieved_chunks})
        meta = ChatMeta(
            route=result.decision.route,
            urgency_flag=result.decision.urgency_flag,
            sources=sources,
            species=result.state.species,
            symptoms=result.state.symptoms,
        )

        if stream:
            async def _sse_events():
                yield f"event: meta\ndata: {json.dumps({'conversation_id': conv_id, 'meta': meta.model_dump()}, ensure_ascii=False)}\n\n"
                reply = result.reply_text
                chunk_size = 64
                for i in range(0, len(reply), chunk_size):
                    yield f"event: delta\ndata: {json.dumps({'delta': reply[i:i + chunk_size]}, ensure_ascii=False)}\n\n"
                yield f"event: done\ndata: {json.dumps({'reply': reply, 'conversation_id': conv_id}, ensure_ascii=False)}\n\n"

            return StreamingResponse(_sse_events(), media_type="text/event-stream")

        return ChatResponse(
            reply=result.reply_text,
            conversation_id=conv_id,
            meta=meta,
        )

    return app


app = create_app()


def run_server() -> None:
    """Point d'entrée CLI pour lancer l'API FastAPI via uvicorn."""
    cfg = get_config()
    uvicorn.run(
        "virtualvet.api:app",
        host=cfg.api_host,
        port=cfg.api_port,
        reload=False,
    )


if __name__ == "__main__":
    run_server()
