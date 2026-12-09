FROM protocol-emulator-reviewer:2a3556117704-arm64

# Separate experiment image. The inherited Debian snapshot fixes package
# resolution; retain dpkg and runtime identities in the execution receipt.
RUN apt-get update && apt-get install -y --no-install-recommends \
    qemu-system-arm busybox-static cpio flex bison bc libssl-dev libelf-dev \
    device-tree-compiler xz-utils && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /opt/linux-integration && dpkg-query -W > /opt/linux-integration/packages.txt
WORKDIR /work
