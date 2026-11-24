FROM node:24-trixie-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    git \
    curl \
    ca-certificates \
    ansible \
    ansible-lint\
    python3 \
    && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --shell /bin/bash claude

RUN npm install -g @anthropic-ai/claude-code

WORKDIR /workspace

CMD ["bash"]
