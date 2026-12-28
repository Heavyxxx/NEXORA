# Un solo servicio: compila la interfaz y la sirve desde la API.
FROM node:24-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app/backend
COPY backend/requirements.lock ./
RUN pip install --no-cache-dir -r requirements.lock
COPY backend/pyproject.toml ./
COPY backend/src ./src
RUN pip install --no-cache-dir --no-deps .
COPY --from=web /app/frontend/dist /app/frontend/dist
ENV WEB_DIR=/app/frontend/dist
USER nobody
CMD ["sh", "-c", "uvicorn nexora_api.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
