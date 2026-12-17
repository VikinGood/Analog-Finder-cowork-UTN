"""Provider del analista para proponer_interpretacion.

AI use disclosure: portions generated with AI (Claude); reviewed by the team.

En fase 2 (sin claves) la fabrica devuelve NoLLMProvider; la cadena Ollama->Groq se
cablea en fase 3. FakeProvider es determinista y solo para tests: no llama a ninguna red
y no inventa numeros (pasa checker.py).
"""

from __future__ import annotations

from datetime import datetime, timezone

from backend.llm_provider import AI_DISCLOSURE, LLMProvider


def get_provider() -> LLMProvider:
    # Reutiliza la fabrica del hackathon (Groq si hay clave, si no NoLLMProvider).
    from backend.analyst.provider import get_analyst_provider
    return get_analyst_provider()


class FakeProvider(LLMProvider):
    """Interpretacion valida y determinista, sin red y sin numeros inventados."""

    model_name = "FakeProvider/fase2-test"

    async def interpret(self, result: dict) -> dict:
        target_id = result.get("target", {}).get("id", result.get("target_id", "unknown"))
        return {
            "cell_id": result.get("cell_id", "unknown"),
            "target_id": target_id,
            "body": result.get("body"),
            "mission_type": result.get("mission_type"),
            "model": self.model_name,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "analog_summary": ("Sitio terrestre con topografia y aridez utiles como analogo "
                               "del objetivo para este tipo de mision."),
            "non_analog_summary": ("No reproduce gravedad, atmosfera, radiacion ni temperaturas "
                                   "absolutas del cuerpo objetivo."),
            "testable_activities": ["Ensayo de analogia de terreno", "Comparacion de material de superficie"],
            "confidence_note": "Interpretacion de prueba determinista; datos limitados.",
            "ai_disclosure": AI_DISCLOSURE,
        }
