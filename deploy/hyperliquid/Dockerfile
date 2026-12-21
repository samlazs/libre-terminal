FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TERMINAL_LOCAL_DIR=/data
COPY deploy/hyperliquid/requirements.txt /tmp/hl-requirements.txt
RUN python -m pip install --no-cache-dir -r /tmp/hl-requirements.txt
COPY terminal /app/terminal
COPY scripts/tests/test_hyperliquid.py scripts/tests/test_hyperliquid_collect.py scripts/tests/test_hyperliquid_railway.py scripts/tests/test_hyperliquid_charts.py /app/scripts/tests/
COPY deploy/hyperliquid/worker.py /app/deploy/hyperliquid/worker.py
COPY scripts/sync_hyperliquid.py /app/scripts/sync_hyperliquid.py
RUN TERMINAL_LOCAL_DIR=/tmp/hl-build-test python scripts/tests/test_hyperliquid.py && \
    TERMINAL_LOCAL_DIR=/tmp/hl-build-test python scripts/tests/test_hyperliquid_collect.py && \
    TERMINAL_LOCAL_DIR=/tmp/hl-build-test python scripts/tests/test_hyperliquid_railway.py && \
    TERMINAL_LOCAL_DIR=/tmp/hl-build-test python scripts/tests/test_hyperliquid_charts.py && \
    python -m py_compile deploy/hyperliquid/worker.py
# Railway mounts /data at runtime; fail startup rather than silently write to ephemeral storage.
CMD ["python", "deploy/hyperliquid/worker.py"]
