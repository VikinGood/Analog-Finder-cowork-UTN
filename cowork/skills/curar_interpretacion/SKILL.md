---
name: curar_interpretacion
triggers: ["regenerá la interpretación", "regenera la interpretacion", "revisá la ficha", "revisa la ficha", "publicá", "publica", "curá la interpretación", "cura la interpretacion"]
views: ["ficha_sitio", "catalogo"]
tools: ["proponer_interpretacion"]
read_only: false
implemented: true
description: "Cura el catálogo IA: regenera, revisa y publica la interpretación de un sitio, pasando esquema y checker (cero números inventados)."
---

# Skill: curar_interpretacion

Cura el catálogo de interpretaciones IA de un sitio: regenera un borrador, lo
somete al esquema y al Critic, y lo deja listo para aprobación del líder. Reemplaza
el script ciego `scripts/cache_interpretations.py` (Prueba 1: tabla antes/después).

## Cuándo se carga
- Disparadores: "regenerá la interpretación", "revisá la ficha", "publicá".
- Vistas: `ficha_sitio`, `catalogo`.

## Tools permitidas (no escribe; crea una propuesta con diff)
- `proponer_interpretacion(cell_id, target_id)`

## Reglas que encapsula (duras)
1. **Reutiliza el prompt y el esquema del analista del hackathon**
   (`backend/analyst`), no inventa un pipeline nuevo.
2. **Cero números inventados.** El borrador llega al líder solo si pasa el esquema
   (`contracts/interpretation.schema.json`) y `backend/analyst/checker.py`.
3. **Un reintento.** Si falla la validación, se reintenta una vez; si vuelve a
   fallar, se informa la falla y no se propone nada.
4. **Siempre muestra publicada vs. borrador** en el diff (texto), para que el líder
   compare antes de aprobar.

## Freno humano
Sí. El borrador queda `AWAITING_HUMAN_APPROVAL`; publicar es escritura y la hace
`confirmar_propuesta` (rol líder, revisor ≠ proponente).
