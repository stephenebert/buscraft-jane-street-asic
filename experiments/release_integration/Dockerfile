ARG REVIEWER_IMAGE
FROM ${REVIEWER_IMAGE}

# The parent pins the ARM64 base, signed Debian snapshot and simulator archive.
# Pass the freshly built parent tag and bind it to its immutable image ID.
RUN apt-get update && apt-get install -y --no-install-recommends \
    qemu-system-arm busybox-static cpio flex bison bc libssl-dev libelf-dev \
    device-tree-compiler xz-utils && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /opt/linux-integration && dpkg-query -W > /opt/linux-integration/packages.txt
WORKDIR /work
