# The guard and Bitwarden's command line program (tresor/README.md). Build it where it runs and
# do not pass the image on: the program inside is GPL-3.0 and would have to come with its source.
FROM python:3.12-slim AS bitwarden
# Bitwarden's free build ("oss"), from https://github.com/bitwarden/clients/releases. A new
# version: change the three lines and run tests/live.
ARG BW_VERSION=2026.11.2
ARG BW_SHA256_AMD64=c03ed7f6612a39e9850b53db9154358e301679a162b06f31acd428be3fa6bd88
ARG BW_SHA256_ARM64=77edb199cba34305152e1d145704d44d64e175870c67872a054ab4e041e48ebb
RUN set -eu; \
    case "$(dpkg --print-architecture)" in \
      amd64) name=linux; sum="$BW_SHA256_AMD64" ;; \
      arm64) name=linux-arm64; sum="$BW_SHA256_ARM64" ;; \
      *) echo "Bitwarden has no program for this processor" >&2; exit 1 ;; \
    esac; \
    python -c 'import sys, urllib.request; urllib.request.urlretrieve(*sys.argv[1:])' \
      "https://github.com/bitwarden/clients/releases/download/cli-v${BW_VERSION}/bw-oss-${name}-${BW_VERSION}.zip" /bw.zip; \
    echo "$sum  /bw.zip" | sha256sum -c -; \
    python -m zipfile -e /bw.zip /out; \
    chmod 755 /out/bw

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 TRESOR_BW=/usr/local/bin/bw
COPY requirements.txt /app/
RUN pip install --require-hashes --only-binary :all: -r /app/requirements.txt \
 && useradd --uid 10002 --no-create-home --shell /usr/sbin/nologin tresor \
 && install -d -o tresor -g tresor -m 700 /data
COPY --from=bitwarden /out/bw /usr/local/bin/bw
COPY puck_proof /app/puck_proof
COPY puck_tresor /app/puck_tresor
WORKDIR /app
USER tresor
VOLUME /data
EXPOSE 8788
HEALTHCHECK --interval=30s --timeout=5s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8788/healthz', timeout=3)"]
CMD ["python", "-m", "puck_tresor"]
