FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8000 \
    DATABASE_PATH=/data/freshgrad.db

WORKDIR /app

# requirements.lock pins every package (with hashes) so a rebuild of the same commit
# installs the same versions. Regenerate it after editing requirements.txt:
#   uv pip compile requirements.txt --python-version 3.12 --python-platform x86_64-manylinux_2_28 --generate-hashes -o requirements.lock
COPY requirements.lock .
# BuildKit cache mount: downloaded/built wheels survive a timed-out or cancelled build,
# so the next attempt on the 1 GB e2-micro resumes instead of starting cold. The cache
# lives in the builder, not in the image.
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --require-hashes -r requirements.lock

COPY app/ ./app/

RUN mkdir -p /data

EXPOSE 8000

CMD ["python", "-m", "app.main"]
