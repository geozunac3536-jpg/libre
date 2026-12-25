FROM python:3.12-slim
WORKDIR /app
COPY servidor_mcp_caja_cerrada.py omnikernel_caja_cerrada.vault.json LICENSE README.md ./
COPY interlocutor ./interlocutor
ENV PYTHONUNBUFFERED=1
EXPOSE 8765
CMD ["python", "-u", "servidor_mcp_caja_cerrada.py", "--modo", "servir", "--host", "0.0.0.0"]
