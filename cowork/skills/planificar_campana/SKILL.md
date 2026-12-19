---
name: planificar_campana
triggers: ["suma", "sumá", "agregá a la campaña", "agrega a la campana", "quitá", "quita", "sacá", "excluí", "exclui", "aplicá pendiente máxima", "aplica pendiente maxima", "pendiente máxima", "filtro de pendiente"]
views: ["mapa_candidatos", "campana"]
tools: ["proponer_cambio_campana", "proponer_filtro_perfil"]
read_only: false
implemented: true
description: "Planifica la lista corta de una campaña: suma, quita o excluye celdas con motivo, y aplica una pendiente máxima como filtro excluyente."
---

# Skill: planificar_campana

Planifica la **lista corta** de una campaña de análogos: suma, quita o excluye
celdas, y aplica una **pendiente máxima** como filtro excluyente del perfil.

## Cuándo se carga
- Disparadores: "sumá", "agregá a la campaña", "quitá", "sacá", "excluí",
  "aplicá pendiente máxima".
- Vistas: `mapa_candidatos`, `campana`.

## Tools permitidas (ninguna escribe; crean una propuesta con diff)
- `proponer_cambio_campana(campaign_id, add[], remove[], exclude[{cell_id, motivo}])`
- `proponer_filtro_perfil(profile_id, max_slope_deg)`

## Reglas que encapsula (duras)
1. **Máximo 10 ítems por campaña.** Si la proyección supera 10, la propuesta se rechaza.
2. **Motivo obligatorio al excluir.** No hay exclusión sin `motivo` (lo exige el
   contrato Pydantic, no solo la base).
3. **No sumar análogos conocidos a "nuevos candidatos".** Una celda marcada como
   `is_known_analog` no entra como candidato nuevo.
4. **El filtro de pendiente es excluyente.** El diff muestra qué celdas saldrían y
   por cuántos grados superan el límite. El umbral de ejemplo para rovers es **15°**
   (editable en el perfil; la fuente se cita en el informe). El `hard_filters` del
   perfil puede seguir en 12° por config: el 15° es el ejemplo de campaña.
5. **Nunca modifica puntajes.** Solo cambia estado (`shortlisted`/`excluded`) y el
   filtro del perfil.

## Freno humano
Sí. Toda propuesta queda `AWAITING_HUMAN_APPROVAL` y solo el líder (revisor ≠
proponente) la confirma con `confirmar_propuesta`.
