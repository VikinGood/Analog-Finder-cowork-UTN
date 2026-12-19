---
name: registrar_nota_campo
triggers: ["cargué una muestra", "cargue una muestra", "nota de campo", "muestra in situ", "observación in situ", "observacion in situ"]
views: ["ficha_sitio"]
tools: ["proponer_nota_campo"]
read_only: false
implemented: false
description: "ESQUELETO (solo diseño): una nota o muestra in situ ajusta la confianza, nunca el puntaje; requiere evidencia y aprobación del líder. La tool proponer_nota_campo NO está implementada."
---

# Skill: registrar_nota_campo  (ESQUELETO / solo diseño)

> **No implementada.** La tool `proponer_nota_campo` y la tabla `field_notes`
> están **diseñadas** pero no implementadas. Esta skill queda como esqueleto para
> el trabajo futuro (responde al punto ciego de datos in situ del proyecto).

## Cuándo se cargaría
- Disparadores: "cargué una muestra", "nota de campo".
- Vistas: `ficha_sitio`.

## Tool (diseñada, NO implementada)
- `proponer_nota_campo(cell_id, kind, value, evidence_url)` → escribiría en
  `field_notes` vía el ciclo propuesta → aprobación.

## Reglas de diseño (duras)
1. Una observación in situ **ajusta la confianza, nunca el puntaje.**
2. Requiere **evidencia** (foto o planilla: `evidence_url`).
3. Requiere **aprobación del líder** (mismo freno humano que el resto).

## Estado
El puente responde a esta intención con un marcador `SKELETON` (no ejecuta
ninguna escritura). Se implementaría en una fase futura, fuera del alcance de la
Entrega 2.
