# Sandbox base image for Python reproduction runs
# Built on slim Python for minimal attack surface

FROM python:3.11-slim

# Security: run as non-root
RUN useradd -m -u 1000 -s /bin/sh sandbox

# Install common debugging/coverage tools
RUN pip install --no-cache-dir coverage pytest requests

# Working directory with proper permissions
WORKDIR /tmp
RUN chown sandbox:sandbox /tmp

USER sandbox

# Healthcheck (optional, for pool management)
HEALTHCHECK --interval=30s --timeout=5s CMD echo "ok"
