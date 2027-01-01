# The last layer of a published server image: the licences, where the source is, what is inside,
# and the number of the source it was built from (server/image-source.sh). release/images.sh uses it.
ARG BASE=scratch
FROM ${BASE}
ARG SERVICE
ARG VERSION
ARG REVISION
ARG SOURCE
COPY LICENSE NOTICE THIRD_PARTY_NOTICES.md SOURCES.md packages.txt /usr/share/doc/puck/
LABEL org.opencontainers.image.title="Puck ${SERVICE}" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.source="https://github.com/FelixSteindorff/PuckAgent" \
      org.opencontainers.image.licenses="GPL-3.0-or-later" \
      org.opencontainers.image.documentation="https://github.com/FelixSteindorff/PuckAgent/blob/main/server/README.md" \
      puck.source="${SOURCE}"
