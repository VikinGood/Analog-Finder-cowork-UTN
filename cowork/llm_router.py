"""Router de proveedores LLM: Ollama (VM 100) primario, Groq de respaldo.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

- Soberanía: el razonamiento va primero a Ollama en la VM 100 (LAN). Si Ollama no
  responde, se cae a Groq sin romper la UI (evidencia de la Prueba 4; en fase 3 se
  deja cableado, se evidencia en fase 5).
- Las claves salen SOLO del .env de la VM 201, nunca del repo.
- Sin ningún proveedor configurado, `complete()` devuelve texto None y el sistema
  sigue funcionando en modo determinista (equivalente a NoLLMProvider).

Ambos proveedores hablan la API OpenAI-compatible (/chat/completions). Este router
es sincrónico (httpx.Client): una sola llamada corta, fácil de testear con stubs.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Optional

# Marcador del .env.example: si la URL de Ollama lo contiene, está sin configurar.
_PLACEHOLDER = "VM100_IP"


@dataclass
class Provider:
    name: str          # "ollama" | "groq"
    base_url: str      # termina en /v1
    api_key: str
    model: str
    router_model: str


@dataclass
class LLMResult:
    text: Optional[str]
    provider: str      # "ollama" | "groq" | "none"
    model: Optional[str]
    error: Optional[str] = None


class LLMRouter:
    def __init__(self, env: Optional[dict] = None, timeout: float = 30.0):
        env = env if env is not None else os.environ
        self._ollama_url = (env.get("OLLAMA_BASE_URL") or "").strip().rstrip("/")
        self._ollama_model = (env.get("OLLAMA_MODEL") or "qwen2.5:7b").strip()
        self._ollama_router = (env.get("OLLAMA_ROUTER_MODEL") or "qwen2.5:3b").strip()
        self._groq_key = (env.get("GROQ_API_KEY") or "").strip()
        self._groq_model = (env.get("GROQ_MODEL") or "llama-3.3-70b-versatile").strip()
        self._groq_url = "https://api.groq.com/openai/v1"
        self.timeout = float((env.get("LLM_TIMEOUT") or "").strip() or timeout)
        # keep_alive de Ollama: mantiene el modelo caliente entre llamadas (demo).
        self._ollama_keep_alive = (env.get("OLLAMA_KEEP_ALIVE") or "10m").strip()

    # --- configuración ------------------------------------------------------
    def _ollama_ok(self) -> bool:
        return bool(self._ollama_url) and _PLACEHOLDER not in self._ollama_url

    def _groq_ok(self) -> bool:
        return bool(self._groq_key)

    def chain(self) -> list[Provider]:
        """Proveedores configurados, en orden de preferencia (Ollama → Groq)."""
        out: list[Provider] = []
        if self._ollama_ok():
            out.append(Provider("ollama", self._ollama_url, "", self._ollama_model, self._ollama_router))
        if self._groq_ok():
            out.append(Provider("groq", self._groq_url, self._groq_key, self._groq_model, self._groq_model))
        return out

    def status(self) -> dict:
        chain = self.chain()
        return {
            "providers": [p.name for p in chain],
            "primary": chain[0].name if chain else "none",
            "ollama_configured": self._ollama_ok(),
            "groq_configured": self._groq_ok(),
        }

    # --- llamada OpenAI-compatible -----------------------------------------
    def _post(self, p: Provider, model: str, messages: list[dict], json_mode: bool):
        import httpx
        payload = {"model": model, "messages": messages, "temperature": 0.2}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if p.name == "ollama" and self._ollama_keep_alive:
            payload["keep_alive"] = self._ollama_keep_alive
        headers = {"Content-Type": "application/json"}
        if p.api_key:
            headers["Authorization"] = f"Bearer {p.api_key}"
        with httpx.Client(timeout=self.timeout) as client:
            r = client.post(f"{p.base_url}/chat/completions", headers=headers, json=payload)
            r.raise_for_status()
            return r.json()["choices"][0]["message"]["content"]

    def complete(self, messages: list[dict], *, json_mode: bool = False,
                 use_router_model: bool = False) -> LLMResult:
        """Primer proveedor que responda gana; si ninguno, LLMResult(text=None)."""
        last_err: Optional[str] = None
        for p in self.chain():
            model = p.router_model if use_router_model else p.model
            try:
                text = self._post(p, model, messages, json_mode)
                return LLMResult(text=text, provider=p.name, model=model)
            except Exception as exc:  # red, timeout, 4xx/5xx, JSON malo
                last_err = f"{p.name}: {exc}"
                continue
        return LLMResult(text=None, provider="none", model=None, error=last_err)

    # --- razonamiento de intención (recibe SOLO las celdas seleccionadas) ---
    def reason(self, llm_context: dict) -> LLMResult:
        """Nota breve de razonamiento. El contexto trae solo las celdas seleccionadas."""
        messages = [
            {"role": "system", "content": (
                "Sos un asistente de planificación de campañas de análogos planetarios. "
                "Respondé en castellano, en una o dos oraciones, usando SOLO los datos de "
                "las celdas provistas. No inventes IDs, mediciones ni fuentes.")},
            {"role": "user", "content": json.dumps(llm_context, ensure_ascii=False)},
        ]
        return self.complete(messages)

    # --- desempate de skill (SLM qwen2.5:3b) --------------------------------
    def choose_skill(self, human_intent: str, current_view: Optional[str],
                     options: list[tuple[str, str]]) -> Optional[tuple[str, str]]:
        """Elige un nombre de skill entre las opciones. Devuelve (nombre, provider) o None."""
        if not options:
            return None
        catalogo = "\n".join(f"- {name}: {desc}" for name, desc in options)
        names = [name for name, _ in options]
        messages = [
            {"role": "system", "content": (
                "Elegís una skill para una intención del usuario. Respondé SOLO con un JSON "
                '{"skill": "<nombre>"} usando exactamente uno de los nombres dados.')},
            {"role": "user", "content": (
                f"Intención: {human_intent}\nVista actual: {current_view}\n"
                f"Skills disponibles:\n{catalogo}\n\nElegí una.")},
        ]
        res = self.complete(messages, json_mode=True, use_router_model=True)
        if not res.text:
            return None
        try:
            name = json.loads(res.text).get("skill")
        except (json.JSONDecodeError, AttributeError):
            # tolera texto suelto: busca un nombre conocido dentro de la respuesta
            name = next((n for n in names if n in res.text), None)
        if name in names:
            return (name, res.provider)
        return None
