# Omni-Scanner da riga di comando in un contenitore: solo core/ e omni_cli/, niente Qt.
#   docker build -t omni-scanner .
#   docker run --rm omni-scanner --version
#   docker run --rm omni-scanner modbus --help
FROM python:3.13-slim

LABEL org.opencontainers.image.title="Omni-Scanner" \
      org.opencontainers.image.description="Modbus, BACnet/IP e strumenti di rete da riga di comando" \
      org.opencontainers.image.source="https://github.com/Catuzze/omni-scanner" \
      org.opencontainers.image.licenses="GPL-3.0-only"

# libpcap: la cattura dei pacchetti (omni capture) la usa se c'e'
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpcap0.8 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
# solo quello che serve al pacchetto (il resto lo esclude .dockerignore)
COPY pyproject.toml VERSION LICENSE README.md ./
COPY core ./core
COPY omni_cli ./omni_cli
COPY edizioni ./edizioni
RUN pip install --no-cache-dir . && rm -rf /src

# utente senza privilegi
RUN useradd --create-home --uid 1000 omni
USER omni
WORKDIR /home/omni

ENTRYPOINT ["omni"]
CMD ["--help"]
