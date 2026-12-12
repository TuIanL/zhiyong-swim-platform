FROM python:3.13.13-slim-trixie@sha256:aa938a849bcb82dce8f49480f056ab82bf5c1c3ebc294f0430f37b6820e7f286

WORKDIR /opt/edge-runtime

COPY pyproject.toml requirements-dev.lock ./
RUN python -m pip install --no-cache-dir -r requirements-dev.lock

COPY src/ src/
RUN python -m pip install --no-cache-dir --no-build-isolation --no-deps . \
    && python -m pip check

USER 65532:65532
CMD ["edge-runtime", "serve"]
