FROM python:3.11.14-slim-bookworm@sha256:65a93d69fa75478d554f4ad27c85c1e69fa184956261b4301ebaf6dbb0a3543d

# This runtime is deliberately limited to Linux ARM64 until another platform
# has reproduced every demonstration. Build with --platform linux/arm64.
RUN test "$(dpkg --print-architecture)" = arm64

COPY runtime-manifest.json install-runtime.py /opt/reviewer/
COPY vvp-base-python.sh /opt/reviewer/icarus-bin/vvp
RUN chmod 755 /opt/reviewer/icarus-bin/vvp

# The fixed archive date pins transitive package resolution as well as Git.
# Disabling expiry is needed for a historical signed Debian snapshot; archive
# signatures and package checksums remain enabled.
RUN rm -f /etc/apt/sources.list.d/debian.sources \
    && printf '%s\n' \
       'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20260919T000000Z bookworm main' \
       'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20260919T000000Z bookworm-security main' \
       > /etc/apt/sources.list.d/reviewer-snapshot.list \
    && apt-get update \
    && apt-get install --yes --no-install-recommends \
       git=1:2.39.5-0+deb12u3 \
       git-man=1:2.39.5-0+deb12u3 \
       ca-certificates=20230311+deb12u1 \
       gcc=4:12.2.0-3 g++=4:12.2.0-3 \
       libc6-dev=2.36-9+deb12u14 make=4.3-4.1 \
    && git config --system --add safe.directory /work \
    && rm -rf /var/lib/apt/lists/*

# Download only the upstream release whose hash is committed in the manifest.
# Keep the complete suite, including its loaders, bundled libraries and Python.
RUN python /opt/reviewer/install-runtime.py

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /work

# The caller supplies an offline, read-only source mount and writable output.
# It creates /work/build/tools/oss-cad-suite -> /opt/oss-cad-suite in build tmpfs.
CMD ["python", "--version"]
