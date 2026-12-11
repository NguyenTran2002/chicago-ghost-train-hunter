# Ghost Train Hunter web app: the React front end (built in stage 1) served by the FastAPI backend, which runs the
# read-only MongoDB MCP server (Node) for the agent. Secrets come from the environment at run time, never the image.

# Stage 1: build the front end (app/web -> app/web/dist).
FROM node:22-slim AS web
WORKDIR /web
COPY app/web/package.json app/web/package-lock.json ./
RUN npm ci
COPY app/web/ ./
RUN npm run build

# Stage 2: Python 3.12 + Node 22 (for the MCP server) + the app.
FROM python:3.12-slim
COPY --from=web /usr/local/bin/node /usr/local/bin/node
COPY --from=web /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
 && npm install -g mongodb-mcp-server@3.5.0 \
 && npm cache clean --force
COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /uvx /bin/

ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY README.md ./
COPY src/ ./src/
RUN uv sync --frozen --no-dev
COPY app/findings.json ./app/findings.json
COPY --from=web /web/dist ./app/web/dist

RUN useradd --create-home --uid 10001 ghost
USER ghost
ENV PORT=8080
EXPOSE 8080
CMD ["sh", "-c", "exec /app/.venv/bin/uvicorn ghost.app:app --host 0.0.0.0 --port ${PORT:-8080}"]
