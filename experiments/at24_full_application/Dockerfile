FROM protocol-emulator-reviewer:ece77901fe1f-arm64
USER root
RUN apt-get update && apt-get install -y --no-install-recommends cmake ninja-build device-tree-compiler gperf && rm -rf /var/lib/apt/lists/*
RUN python3 -m pip install --no-cache-dir pyelftools==0.29 PyYAML==6.0.2 packaging==24.2
WORKDIR /work
