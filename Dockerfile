# A stage of its own, so that Dependabot can update the version.
FROM ghcr.io/astral-sh/uv:0.14.0 AS uv

# The model for search by meaning. Its files are the same for all processors.
FROM --platform=$BUILDPLATFORM python:3.14.11-slim-trixie AS model
COPY detexiv/search/model_files.py .
RUN python model_files.py /model

FROM python:3.14.11-slim-trixie AS build
COPY --from=uv /uv /bin/
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev

FROM python:3.14.11-slim-trixie
LABEL org.opencontainers.image.source=https://github.com/45678XYZ/detexiv
LABEL org.opencontainers.image.licenses=Apache-2.0
RUN useradd --system --create-home detexiv
WORKDIR /app
COPY --from=build /app/.venv .venv
COPY --from=model /model .cache/mdbr-leaf-ir
COPY . .
ARG VERSION=dev
# Only one process for the web, because each one needs memory for its copy of the model.
ENV DETEXIV_VERSION=$VERSION PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 WEB_CONCURRENCY=1
# The settings require these two values, but nothing here uses them.
RUN DJANGO_SECRET_KEY=unused POSTGRES_PASSWORD=unused python manage.py collectstatic --no-input
USER detexiv
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate && exec gunicorn detexiv.wsgi --bind=0.0.0.0:8000 --threads=8 --worker-tmp-dir=/dev/shm"]
