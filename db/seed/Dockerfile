# Cargador de datos de un solo uso para docker compose (fase 1).
FROM python:3.12-slim

WORKDIR /seed
COPY db/seed/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# El código y los datos se montan como volumen de solo lectura desde compose,
# así el contenedor es chico y no duplica el GeoJSON en la imagen.
CMD ["python", "/repo/db/seed/load_all.py"]
