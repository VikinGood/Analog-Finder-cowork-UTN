# Capturas del panel Co-Work — evidencia Prueba 2/3/4 (fase 5)

Capturas pendientes de generar manualmente (flujo en vivo contra el puente).

## Preparación (una vez)

Stack co-work en la VM 201 (ya levantado en la fase 5):

    docker compose --profile cowork up -d mcp bridge   # puente :8080, MCP :8765

Panel en la notebook:

    cd frontend
    npm run dev        # Vite, proxy /cowork y /health a http://10.0.0.25:8080

Abrir el navegador en la URL que imprime Vite (por defecto http://localhost:5173).

## Capturas a tomar (guardar acá, en cowork/evidencia/capturas/)

1. `01_flujo_commit.png` — Rol analista1: seleccionar celdas mars_base de CMP-001,
   intención "sumá estas a la campaña" → tarjeta de diff (propuesta
   AWAITING_HUMAN_APPROVAL); cambiar a lider1 y aprobar → estado COMMITTED.
2. `02_estado_503.png` — Con `docker compose --profile cowork stop mcp`, recargar el
   panel: bloqueo total en 503 (ningún botón escribe).
   (Reanudar con `docker compose --profile cowork start mcp`.)
3. `03_tabla_auditoria.png` — Tabla de auditoría (solo lectura) con la cadena
   proposal → decision → commit de CMP-001.

La evidencia automática de estas mismas propiedades ya está en
`../pytest_filtro_gandalf.txt` (4/4) y `../audit_trace.jsonl` (cadena válida).
