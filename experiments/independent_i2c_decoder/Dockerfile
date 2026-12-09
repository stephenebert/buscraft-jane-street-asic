# SPDX-License-Identifier: Apache-2.0
FROM debian:bookworm-20250203-slim@sha256:40b107342c492725bc7aacbe93a49945445191ae364184a6d24fedb28172f6f7
RUN rm -f /etc/apt/sources.list.d/debian.sources && \
    printf '%s\n' 'deb [check-valid-until=no] http://snapshot.debian.org/archive/debian/20250203T000000Z bookworm main' > /etc/apt/sources.list && \
    apt-get update && \
    apt-get install -y --no-install-recommends sigrok-cli=0.7.2-1+b1 libsigrokdecode4=0.5.3-4 libsigrok4=0.5.2-4 python3=3.11.2-1+b1 && \
    rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 LC_ALL=C.UTF-8
WORKDIR /src
