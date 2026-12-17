# AGENT_BOOTSTRAP.md — Analog Finder Co-Work (Entrega 2, UTN FRBA)

Leelo antes de cada tarea, junto con docs/ESTADO_UTN.md. Los subagentes no ven el chat.

## Reglas no negociables
1. Zero Blind Buttons: ninguna ruta del puente ni botón de la UI escribe en la base.
   Solo el servidor MCP (rol mcp_rw) escribe, y solo dentro de confirmar_propuesta.
2. Toda operación que modifica datos se divide en proponer_* (diff, sin escribir)
   y confirmar_propuesta (rol lider, revisor distinto del proponente).
3. Lo que devuelve el LLM se valida con Pydantic antes de llegar a una tool.
   Las interpretaciones pasan además por backend/analyst/checker.py.
4. Nunca inventar mediciones, fuentes ni IDs. Lo no verificado se marca UNVERIFIED.
5. Nunca tocar el repo original VikinGood/planetary-twin-ai.
6. Nunca versionar .env ni claves. Nunca leer frontend/public/data completo: usar la muestra.
7. Código en inglés; UI, skills y documentación en castellano.

## Flujo de trabajo
- Una fase por vez. Al terminar: actualizar docs/ESTADO_UTN.md, commit "fase N: resumen", STOP y reporte.
- Si algo es ambiguo, preguntar. No ampliar el alcance sin aprobación.

## Filtro Gandalf (antes de cerrar cualquier fase)
1. MCP apagado o MCP_ENABLED=false: ninguna escritura posible (503).
2. La selección carga la SKILL.md correcta.
3. Toda escritura pasa por diff y aprobación del líder.
4. Todo queda en audit_trace con hash encadenado; sin claves en el repo.
