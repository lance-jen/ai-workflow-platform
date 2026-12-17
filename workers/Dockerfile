# syntax=docker/dockerfile:1
# Base pinned by digest; dependencies pinned by uv.lock. Runs as non-root with a read-only root fs.
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d AS build
COPY --from=ghcr.io/astral-sh/uv:0.9.16 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY rag ./rag
COPY triage ./triage
COPY demo ./demo
COPY ops ./ops
RUN uv sync --frozen --no-dev

FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app \
 && apt-get update && apt-get install -y --no-install-recommends openssh-client \
 && rm -rf /var/lib/apt/lists/*          # ssh for the Ansible worker (ops/ansible.py)
COPY --from=build --chown=root:root /app /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
USER 10001
ENTRYPOINT ["python", "-m", "rag.worker"]
