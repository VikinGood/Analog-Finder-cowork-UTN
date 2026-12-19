---
name: auditar_candidatos
triggers: ["compará", "compara", "auditá", "audita", "qué riesgos", "que riesgos", "cuál conviene", "cual conviene", "revisá los riesgos"]
views: []
tools: []
read_only: true
implemented: true
description: "Solo lectura: compara las celdas seleccionadas, marca riesgos (pendiente, confianza, datos in situ, cercanía a análogos) y sugiere la skill que haría el cambio, sin ejecutarlo."
---

# Skill: auditar_candidatos

**Solo lectura.** Compara las celdas seleccionadas y marca riesgos. No tiene
ninguna tool de escritura: nunca propone ni confirma cambios.

## Cuándo se carga
- Disparadores: "compará", "auditá", "qué riesgos", "cuál conviene".
- Vistas: cualquiera.

## Tools permitidas
- Ninguna. Solo lee los Resources del MCP (`analog://cells/...`,
  `analog://campaigns/...`, `analog://profiles/...`).

## Reglas que encapsula (duras)
1. **Cita solo IDs y valores leídos de los Resources.** No inventa mediciones,
   fuentes ni IDs; lo no verificado se marca `UNVERIFIED`.
2. **Marca:** pendiente mayor al límite del perfil, confianza baja, falta de datos
   in situ y cercanía a análogos conocidos.
3. **Devuelve una tabla** con una fila por celda.
4. **Sugiere la skill** que haría el cambio (p. ej. `planificar_campana`) **sin
   ejecutarlo.**

## Freno humano
No aplica: no escribe. Es el camino seguro por defecto cuando el enrutado no puede
desempatar.
