# Test-runner image used by the DockerTestRunner (phase 5).
#
# Contains only Python and a pinned pytest. Repository dependencies are NOT baked in: they are
# checked (offline) or installed (only with an explicitly configured network) in a separate,
# restricted install container. Build:
#
#   docker build -t self-healing-test-runner:py3.13 -f docker/test-runner.Dockerfile docker
#
# Record the resulting image id/digest in experiments (the runner stores it per test run).
ARG PYTHON_IMAGE=python:3.13-slim
FROM ${PYTHON_IMAGE}

ARG PYTEST_VERSION=8.3.4
RUN python -m pip install --no-cache-dir --disable-pip-version-check "pytest==${PYTEST_VERSION}" \
    && rm -rf /root/.cache

ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_INPUT=1 \
    PYTHONUNBUFFERED=1

# Unprivileged default user; the runner also passes --user 65534:65534 explicitly.
USER 65534:65534
WORKDIR /work
