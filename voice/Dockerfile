# The sound of a call with Puck (docs/voice.md). Everything it needs is inside: the two small
# models that notice speech and the end of a sentence come with Pipecat.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 ORT_DISABLE_TELEMETRY=1
COPY requirements.txt /app/
RUN pip install --no-deps --require-hashes --only-binary :all: -r /app/requirements.txt \
 && useradd --uid 10003 --no-create-home --shell /usr/sbin/nologin puckvoice
COPY puck_voice /app/puck_voice
WORKDIR /app
USER puckvoice
EXPOSE 8791
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8791/healthz', timeout=3)"]
CMD ["python", "-m", "puck_voice"]
