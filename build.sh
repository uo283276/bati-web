#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# build.sh — Build and push the BATI Web Docker image to Docker Hub
#
# Usage:
#   ./build.sh              → builds and pushes mgpereira/bati-web:latest
#   ./build.sh 1.2.3        → builds and pushes mgpereira/bati-web:1.2.3
#                             (also tags as :latest)
#
# Requirements:
#   - Docker with buildx support (Docker Desktop or docker buildx install)
#   - Logged in to Docker Hub: docker login
# ─────────────────────────────────────────────────────────────────────────────

set -euo pipefail

IMAGE="mgpereira/bati-web"
TAG="${1:-latest}"

PLATFORMS="${PLATFORMS:-linux/amd64,linux/arm64}"

echo "🔨 Building ${IMAGE}:${TAG} for ${PLATFORMS}..."

# Build and push in one step using buildx
if [ "${TAG}" != "latest" ]; then
    # Version tag: push both the version tag and :latest
    docker buildx build \
        --platform "${PLATFORMS}" \
        -t "${IMAGE}:${TAG}" \
        -t "${IMAGE}:latest" \
        --push \
        .
else
    docker buildx build \
        --platform "${PLATFORMS}" \
        -t "${IMAGE}:latest" \
        --push \
        .
fi

echo ""
echo "✅  Pushed ${IMAGE}:${TAG} to Docker Hub"
echo ""
echo "Users can now run (see README.md):"
echo "  1. put docker-compose.yml and .env.example (renamed to .env) in one folder"
echo "  2. set DATA_1 (and DATA_2..DATA_5 if needed) in .env to their data folders"
echo "  3. docker compose up -d"
echo "  4. open http://localhost:8000"
