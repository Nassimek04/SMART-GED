# Frontend SmartGED — build Vite multi-stage servi par Nginx.
#
# Contexte de build : frontend/ (voir docker-compose.yml).
# VITE_API_URL est figée au build : en Docker elle vaut « /api/v1 »,
# Nginx proxifie alors /api/ vers le service backend (pas de CORS).

# ---------------------------------------------------------------------------
# Stage 1 : build
# ---------------------------------------------------------------------------
FROM node:22-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

ARG VITE_API_URL=/api/v1
ENV VITE_API_URL=${VITE_API_URL}
RUN npm run build

# ---------------------------------------------------------------------------
# Stage 2 : service statique Nginx (fallback SPA + proxy API)
# ---------------------------------------------------------------------------
FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
