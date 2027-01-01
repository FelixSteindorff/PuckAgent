# nanoMuse in a container: the agent sees only /data and /workspace.
#
#   docker build -t nanomuse .
#   docker run -d -p 8787:8787 --env-file .env -v nanomuse-data:/data -v $PWD/workspace:/workspace nanomuse
#   docker run -it --rm --env-file .env -v nanomuse-data:/data -v $PWD/workspace:/workspace nanomuse chat
#
# With a browser (Chromium + Playwright, ~400 MB more; the browser tool is on). It runs with a
# window on a virtual screen; `-e NANOMUSE_BROWSER_HEADLESS=1` on `docker run` runs it headless:
#   docker build --build-arg WITH_BROWSER=1 -t nanomuse:browser .
#
# Two steps. `puck` is everything but the browser itself: this is what release/images.sh publishes,
# because the browser is Google's Chrome, which we may not pass on. The last step fetches it on the
# machine that runs it. READY names a published image to start from instead of building the first.
ARG READY=puck

# Node runs the small programs some connectors are made of (nanomuse/connectors.py)
FROM node:24-slim AS node

FROM python:3.12-slim AS puck
LABEL org.opencontainers.image.licenses="GPL-3.0-or-later" \
      org.opencontainers.image.source="https://github.com/FelixSteindorff/PuckAgent"

# Override for a regional PyPI mirror, e.g.
#   docker build --build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple .
ARG PIP_INDEX_URL=https://pypi.org/simple
# 1 = the browser tool, with what its browser needs
ARG WITH_BROWSER=0

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL} \
    NANOMUSE_DATA_DIR=/data \
    NANOMUSE_WORKSPACE=/workspace \
    NANOMUSE_CONFIG=/app/config/config.toml \
    NANOMUSE_IN_CONTAINER=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

# tini is the first process: it clears away what the browser and the shell tool leave behind when
# they end, which would otherwise pile up while the container runs. nftables keeps commands out of
# the home network (nanomuse/fence.py)
RUN apt-get update \
 && apt-get install -y --no-install-recommends tini nftables \
 && rm -rf /var/lib/apt/lists/*

# muse is Puck; agent runs the commands (nanomuse/apart.py, when the container starts as root,
# as server/docker-compose.yml does). The workspace is what they share.
RUN useradd --create-home --uid 1000 muse \
 && groupadd --gid 1500 workspace && groupadd --gid 1501 offline \
 && useradd --create-home --uid 1500 --gid workspace agent \
 && usermod --append --groups workspace muse \
 && chmod 700 /home/muse && chmod 2770 /home/agent \
 && mkdir -p /data /workspace /app/config \
 && chown -R muse:muse /data /workspace /app/config

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/LICENSE /usr/share/doc/nodejs/copyright
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && npm --version

WORKDIR /app
COPY pyproject.toml README.md LICENSE ./
COPY nanomuse ./nanomuse
COPY tresor/puck_proof ./tresor/puck_proof
COPY --chown=muse:muse config/config.example.toml ./config/config.example.toml

# compileall: the base image leaves Python's own modules uncompiled, and one small Python starts
# with every command (nanomuse/apart.py): 25 ms instead of 150
RUN if [ "$WITH_BROWSER" = "1" ]; then \
      apt-get update \
      && apt-get install -y --no-install-recommends libatomic1 xvfb \
      && pip install --no-cache-dir ".[browser,channels]" \
      && playwright install-deps chromium \
      && install -d -m 1777 /tmp/.X11-unix \
      && rm -rf /var/lib/apt/lists/*; \
    else \
      pip install --no-cache-dir ".[channels]"; \
    fi \
 && python -m compileall -q -l /usr/local/lib/python3.12 /usr/local/lib/python3.12/json \
      /usr/local/lib/python3.12/re /usr/local/lib/python3.12/collections \
 && ln -s /workspace /app/workspace \
 && install -o muse -g muse -m 644 config/config.example.toml config/config.toml

# the ordinary browser with a window, on a virtual screen; 1 = headless, which takes less memory
ENV NANOMUSE_BROWSER_HEADLESS=0

USER muse
VOLUME ["/data", "/workspace"]
EXPOSE 8787

# For the default `serve` command; a container running `chat` or `run` has no server and
# shows unhealthy, which `--no-healthcheck` on `docker run` turns off.
# -I: nothing from the current or the home folder is loaded, see nanomuse/launch.py.
HEALTHCHECK --interval=30s --timeout=5s CMD python -I -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8787/api/health', timeout=3).status == 200 else 1)"

ENTRYPOINT ["tini", "--", "python", "-I", "-u", "-B", "-m", "nanomuse.launch"]
# The phone app. Override with `chat`, `run "..."`, `daemon`, ...
CMD ["serve", "--host", "0.0.0.0", "--no-qr"]

FROM ${READY}
ARG WITH_BROWSER=0
USER root
RUN if [ "$WITH_BROWSER" = "1" ]; then \
      playwright install chromium && chmod -R a+rX /ms-playwright; \
    fi
# the browser tool is on in the browser image ("1"); anything else leaves config.toml alone
ENV NANOMUSE_BROWSER_ENABLED=${WITH_BROWSER}
USER muse
