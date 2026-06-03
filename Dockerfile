# ─────────────────────────────────────────────────────────────────────────────
# BATI Web — Docker image
#
# This image contains ONLY the FastAPI web application and the Docker CLI.
# The BATI bioinformatics tools (bsniffer, genetuner, bgmix, tbex, BLAST...)
# run in project-specific mohingudino/bati:multiv3 containers launched by the
# web app through the mounted Docker socket.
#
# The Docker socket (/var/run/docker.sock) is mounted at runtime so this
# container can create and exec into BATI tool containers.
# ─────────────────────────────────────────────────────────────────────────────

FROM python:3.11-bookworm

# ── Docker CLI (client only, no daemon) ───────────────────────────────────────
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        ca-certificates curl gnupg \
 && install -m 0755 -d /etc/apt/keyrings \
 && curl -fsSL https://download.docker.com/linux/debian/gpg \
        | gpg --dearmor -o /etc/apt/keyrings/docker.gpg \
 && chmod a+r /etc/apt/keyrings/docker.gpg \
 && arch="$(dpkg --print-architecture)" \
 && echo "deb [arch=${arch} signed-by=/etc/apt/keyrings/docker.gpg] \
          https://download.docker.com/linux/debian bookworm stable" \
        > /etc/apt/sources.list.d/docker.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends docker-ce-cli \
 && rm -rf /var/lib/apt/lists/*

# ── Python dependencies ───────────────────────────────────────────────────────
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ── Application code ──────────────────────────────────────────────────────────
COPY . .

# ── Runtime configuration ─────────────────────────────────────────────────────
# WORKSPACE_DIR      — default browsable root inside this container
# PROJECTS_DIR       — fixed BATI project registry and sidecar folder
# HOST / PORT        — uvicorn bind address
ENV WORKSPACE_DIR=/Users \
    PROJECTS_DIR=/bati-projects \
    BATI_IMAGE=mohingudino/bati:multiv3 \
    HOST=0.0.0.0 \
    PORT=8000

EXPOSE 8000

CMD ["sh", "-c", "uvicorn apps.api.bati_api.main:app --host ${HOST} --port ${PORT}"]
