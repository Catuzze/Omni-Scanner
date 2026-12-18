"""Errori del banco (contratto, sez. 2): un'operazione che solleva LabError non cambia lo stato."""

KINDS = ("illegal_address", "illegal_value", "read_only", "unknown_device", "offline",
         "unknown_point", "unknown_fault", "bad_request")

# codice d'eccezione Modbus da rispondere; None = nessuna risposta (il client va in timeout)
MODBUS_EXCEPTION = {"illegal_address": 2, "read_only": 2, "illegal_value": 3,
                    "unknown_device": None, "offline": None}


class LabError(Exception):
    def __init__(self, kind: str, message: str = ""):
        if kind not in KINDS:
            raise ValueError(f"tipo di errore sconosciuto: {kind}")
        super().__init__(message or kind)
        self.kind = kind
        self.message = message or kind
