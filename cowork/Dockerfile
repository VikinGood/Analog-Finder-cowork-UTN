# Imagen del servidor MCP y de los tests de fase 2.
# AI use disclosure: generated with AI assistance; reviewed by the team.
FROM python:3.12-slim

WORKDIR /repo
COPY cowork/requirements.txt /tmp/req.txt
RUN pip install --no-cache-dir -r /tmp/req.txt

ENV PYTHONPATH=/repo
# el repo se monta en /repo al correr (ver docker-compose, perfil cowork)
CMD ["python", "-m", "cowork.mcp_server"]
