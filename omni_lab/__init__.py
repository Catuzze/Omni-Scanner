"""Omni-Scanner Lab: banco di simulazione per collaudo (dispositivi virtuali Modbus TCP, poi BACnet/IP).

Pacchetto a parte dall'app desktop e dalla CLI: nessuna dipendenza da Qt e nessuna dipendenza web
(il pannello e' servito dalla libreria standard). Contratto in docs/lab/CONTRATTO.md."""

SCHEMA_PROFILE = "omni-lab/profile@1"
SCHEMA_BENCH = "omni-lab/bench@1"
EVENTS_MAX = 200
