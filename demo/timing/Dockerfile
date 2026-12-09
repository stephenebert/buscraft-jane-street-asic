FROM python:3.11.14-slim-bookworm@sha256:65a93d69fa75478d554f4ad27c85c1e69fa184956261b4301ebaf6dbb0a3543d

# Bookworm package versions checked against Debian's official package index.
# cocotb builds from source on architectures without a published wheel.
# Remove its compiler after installation; source is mounted read-only at execution.
RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        iverilog=11.0-1.1+b1 make=4.3-4.1 g++=4:12.2.0-3 \
    && python -m pip install --no-cache-dir cocotb==2.0.1 find_libpython==0.5.1 \
    && apt-get purge --yes --auto-remove g++ \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /work
