ARG REQUIREMENTS=dev

FROM scratch AS source-dev
COPY . /app/

# Keep test tools, internal documentation and mobile sources out of runtime layers.
FROM python:3.12-slim AS source-prod
COPY apps/ /app/apps/
COPY config/ /app/config/
COPY docker/entrypoint.sh /app/docker/entrypoint.sh
COPY manage.py /app/
# play_readiness reads targetSdk from this file. No signing properties are copied.
COPY mobile/android/app/build.gradle /app/mobile/android/app/build.gradle
RUN rm /app/apps/accounts/management/commands/bootstrap_demo.py \
       /app/apps/web/templates/web/review_demo.html

FROM source-${REQUIREMENTS} AS source

FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential libpq5 curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements/ /app/requirements/
ARG REQUIREMENTS
RUN python -m pip install --upgrade pip==26.3.1 \
    && python -m pip install -r /app/requirements/${REQUIREMENTS}.txt

RUN adduser --disabled-password --gecos "" appuser \
    && mkdir -p /app/static /app/media \
    && chown appuser:appuser /app /app/static /app/media
COPY --from=source --chown=appuser:appuser /app/ /app/
RUN chmod +x /app/docker/entrypoint.sh
USER appuser

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["api"]
