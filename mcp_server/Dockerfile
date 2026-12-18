FROM python:3.12-slim

WORKDIR /app

COPY mcp_server/requirements.txt mcp_server/requirements.txt
RUN pip install --no-cache-dir -r mcp_server/requirements.txt

COPY mcp_server/ mcp_server/

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 mcp
USER mcp

ENV PORT=8080
EXPOSE 8080

CMD ["sh", "-c", "uvicorn mcp_server.server:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
