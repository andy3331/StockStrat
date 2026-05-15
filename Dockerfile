# syntax=docker/dockerfile:1.7

FROM node:24-bookworm-slim AS web-deps
WORKDIR /workspace
COPY package.json package-lock.json ./
COPY apps/web/package.json apps/web/package.json
COPY packages/shared/package.json packages/shared/package.json
RUN npm install

FROM node:24-bookworm-slim AS web-dev
WORKDIR /workspace
ENV NODE_ENV=development
COPY --from=web-deps /workspace/node_modules ./node_modules
COPY package.json package-lock.json ./
COPY apps/web/package.json apps/web/package.json
COPY packages/shared/package.json packages/shared/package.json
EXPOSE 3000

FROM python:3.12-slim AS api-dev
WORKDIR /workspace/apps/api
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
COPY apps/api/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
EXPOSE 8000
