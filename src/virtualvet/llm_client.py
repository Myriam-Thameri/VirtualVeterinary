"""Couche d'abstraction LLM interchangeable (Mock, OpenAI-compatible, Hugging Face/PEFT)."""

from __future__ import annotations

import gc
import json
import re
from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any

import httpx

from virtualvet.config import VirtualVetConfig


class LLMBackendError(RuntimeError):
    """Erreur levée lorsqu'un backend LLM échoue ou renvoie une réponse invalide."""


class LLMTimeoutError(LLMBackendError):
    """Erreur levée lorsqu'un backend LLM dépasse le délai imparti."""


def _extract_json_object(raw: str) -> dict[str, Any] | None:
    """Extrait le premier objet JSON valide depuis une sortie texte potentiellement balisée."""
    cleaned = raw.strip()
    if not cleaned:
        return None

    # 1. Essai direct
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass

    # 2. Bloc Markdown ```json ... ``` (recherche gloutonne bornée par fence fermant)
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, flags=re.DOTALL)
    if fenced:
        try:
            parsed = json.loads(fenced.group(1))
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass

    # 3. Balayage d'accolades équilibrées hors chaînes pour gérer préambule/postambule
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(cleaned):
        if ch != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(cleaned[idx:])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue
    return None


class BaseLLMClient(ABC):
    """Interface commune pour tout backend LLM texte/multimodal."""

    @abstractmethod
    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = 800,
    ) -> str:
        """Génère une réponse textuelle à partir d'un prompt et d'un prompt système."""

    def generate_stream(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = 800,
    ) -> Iterator[str]:
        """Génère la réponse par morceaux (repli synchrone par défaut)."""
        yield self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )

    def generate_json(
        self,
        prompt: str,
        system_prompt: str | None = None,
        fallback: dict[str, Any] | None = None,
        max_tokens: int | None = 400,
    ) -> dict[str, Any]:
        """Génère et parse un objet JSON avec repli propre en cas de JSON malformé."""
        raw = self.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=0.0,
            max_tokens=max_tokens,
        )
        parsed = _extract_json_object(raw)
        if parsed is not None:
            return parsed
        return dict(fallback) if fallback is not None else {}


class MockOrRuleFallbackClient(BaseLLMClient):
    """Client léger déterministe permettant de tester tout le flux sans clé API ni GPU."""

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = 800,
    ) -> str:
        return json.dumps(
            {
                "note": "Mode MockOrRuleFallbackClient actif : logique déterministe exécutée.",
                "prompt_preview": prompt[:180],
            },
            ensure_ascii=False,
        )


class OpenAICompatibleClient(BaseLLMClient):
    """Client compatible avec vLLM, Ollama, LM Studio ou toute API /v1/chat/completions."""

    def __init__(self, config: VirtualVetConfig) -> None:
        self.base_url = config.openai_base_url.rstrip("/")
        self.api_key = config.openai_api_key
        self.model = config.openai_model
        self.timeout_s = float(config.openai_timeout_s)
        self.num_ctx = int(config.llm_num_ctx)
        self.stream = bool(config.llm_stream)

    def _build_headers_and_payload(
        self,
        prompt: str,
        system_prompt: str | None,
        temperature: float,
        max_tokens: int | None,
        stream: bool,
    ) -> tuple[dict[str, str], dict[str, Any]]:
        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})

        headers = {"Content-Type": "application/json"}
        if self.api_key and self.api_key != "EMPTY":
            headers["Authorization"] = f"Bearer {self.api_key}"

        effective_predict = max_tokens if max_tokens is not None else 512
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": effective_predict,
            "stream": stream,
        }
        if "11434" in self.base_url or "ollama" in self.base_url.lower():
            payload["options"] = {
                "num_ctx": self.num_ctx,
                "num_predict": effective_predict,
            }
        return headers, payload

    def _http_timeout(self) -> httpx.Timeout:
        return httpx.Timeout(self.timeout_s, connect=min(10.0, self.timeout_s))

    def generate_stream(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = 800,
    ) -> Iterator[str]:
        headers, payload = self._build_headers_and_payload(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        try:
            with httpx.Client(timeout=self._http_timeout()) as client:
                with client.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=payload,
                ) as response:
                    response.raise_for_status()
                    for line in response.iter_lines():
                        if not line:
                            continue
                        clean = line.strip()
                        if not clean.startswith("data:"):
                            continue
                        data_str = clean[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk.get("choices") or []
                        if not choices:
                            continue
                        delta = choices[0].get("delta") or {}
                        token = delta.get("content")
                        if isinstance(token, str) and token:
                            yield token
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"Le service LLM ({self.model}) a dépassé le délai de {self.timeout_s:.0f} s."
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise LLMBackendError(
                f"Erreur HTTP {exc.response.status_code} du backend LLM ({self.model})."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMBackendError(
                f"Impossible de joindre le backend LLM ({self.base_url}) : {exc}"
            ) from exc

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = 800,
    ) -> str:
        if self.stream:
            collected = "".join(
                self.generate_stream(
                    prompt=prompt,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            ).strip()
            if not collected:
                raise LLMBackendError("Le backend LLM a renvoyé un flux vide.")
            return collected

        headers, payload = self._build_headers_and_payload(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
        )
        try:
            with httpx.Client(timeout=self._http_timeout()) as client:
                response = client.post(
                    f"{self.base_url}/chat/completions", headers=headers, json=payload
                )
                response.raise_for_status()
                data = response.json()
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"Le service LLM ({self.model}) a dépassé le délai de {self.timeout_s:.0f} s."
            ) from exc
        except httpx.HTTPStatusError as exc:
            raise LLMBackendError(
                f"Erreur HTTP {exc.response.status_code} du backend LLM ({self.model})."
            ) from exc
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMBackendError(
                f"Impossible de joindre le backend LLM ({self.base_url}) : {exc}"
            ) from exc

        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMBackendError("Réponse inattendue du backend LLM OpenAI-compatible.") from exc
        if not isinstance(content, str) or not content.strip():
            raise LLMBackendError("Le backend LLM a renvoyé une réponse vide.")
        return content.strip()


class HuggingFaceLocalClient(BaseLLMClient):
    """Charge un modèle causal local + adaptateur PEFT/LoRA/QLoRA fine-tuné."""

    def __init__(self, config: VirtualVetConfig) -> None:
        self.config = config
        self._tokenizer: Any = None
        self._model: Any = None
        self._loaded = False

    def _ensure_loaded(self) -> None:
        """Charge le modèle de base et, si configuré, l'adaptateur LoRA/QLoRA PEFT."""
        if self._loaded:
            return
        try:
            import torch
            from peft import PeftModel
            from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
        except ImportError as exc:
            raise LLMBackendError(
                "Installez l'extra 'hf' (`pip install -e '.[hf]'`) pour utiliser HuggingFaceLocalClient."
            ) from exc

        cuda_ok = torch.cuda.is_available()
        quant_config = None
        if self.config.hf_load_in_4bit:
            if not cuda_ok:
                raise LLMBackendError(
                    "La quantification QLoRA 4-bit (bitsandbytes) nécessite CUDA, mais torch.cuda.is_available() est False."
                )
            try:
                import bitsandbytes  # noqa: F401
            except ImportError as exc:
                raise LLMBackendError(
                    "Installez `bitsandbytes>=0.46.1` pour charger un modèle en 4-bit."
                ) from exc
            quant_config = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=torch.bfloat16,
            )

        self._tokenizer = AutoTokenizer.from_pretrained(self.config.hf_base_model_id)
        if self._tokenizer.pad_token is None:
            self._tokenizer.pad_token = self._tokenizer.eos_token

        target_dtype = torch.bfloat16 if cuda_ok else torch.float32
        model_kwargs: dict[str, Any] = {
            "device_map": self.config.hf_device_map,
            "quantization_config": quant_config,
        }
        try:
            base_model = AutoModelForCausalLM.from_pretrained(
                self.config.hf_base_model_id,
                dtype=target_dtype,
                **model_kwargs,
            )
        except TypeError:
            base_model = AutoModelForCausalLM.from_pretrained(
                self.config.hf_base_model_id,
                torch_dtype=target_dtype,
                **model_kwargs,
            )

        if self.config.hf_lora_adapter_path:
            self._model = PeftModel.from_pretrained(base_model, self.config.hf_lora_adapter_path)
        else:
            self._model = base_model

        self._model.eval()
        self._loaded = True

    def unload(self) -> None:
        """Libère le modèle de la mémoire/VRAM."""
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

    def _input_device(self) -> Any:
        try:
            return next(self._model.parameters()).device
        except StopIteration:
            return self._model.device

    def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> str:
        import torch

        self._ensure_loaded()

        full_user_prompt = (
            f"{system_prompt.strip()}\n\n{prompt.strip()}"
            if system_prompt
            else prompt.strip()
        )
        messages = [{"role": "user", "content": full_user_prompt}]

        if getattr(self._tokenizer, "chat_template", None):
            text = self._tokenizer.apply_chat_template(
                messages,
                tokenize=False,
                add_generation_prompt=True,
            )
        else:
            text = f"<s>[INST] {full_user_prompt} [/INST]"

        inputs = self._tokenizer([text], return_tensors="pt").to(self._input_device())
        do_sample = temperature > 0.0
        max_new = max_tokens if max_tokens is not None else self.config.hf_max_new_tokens
        try:
            with torch.no_grad():
                outputs = self._model.generate(
                    **inputs,
                    max_new_tokens=max_new,
                    temperature=temperature if do_sample else None,
                    do_sample=do_sample,
                    pad_token_id=self._tokenizer.pad_token_id,
                    eos_token_id=self._tokenizer.eos_token_id,
                )
        except Exception as exc:
            raise LLMBackendError(f"Échec de génération HuggingFaceLocalClient : {exc}") from exc

        new_tokens = outputs[0][inputs["input_ids"].shape[1] :]
        return self._tokenizer.decode(new_tokens, skip_special_tokens=True).strip()


def build_llm_client(config: VirtualVetConfig) -> BaseLLMClient:
    """Fabrique le client LLM selon la configuration."""
    if config.llm_backend == "openai_compatible":
        return OpenAICompatibleClient(config)
    if config.llm_backend == "hf_local":
        return HuggingFaceLocalClient(config)
    return MockOrRuleFallbackClient()
