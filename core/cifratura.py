"""Dati cifrati di questo PC, senza Qt (7.25: prima stava in core/assistente_chiave.py).

La cartella dei dati dell'utente (%LOCALAPPDATA%\\<cartella dati>) e la cifratura DPAPI di Windows
(CryptProtectData: legge solo lo stesso utente sullo stesso PC). La usa core/distech.py per
l'accesso ai controller. SCANNER_DATI_DIR prende il posto della cartella (prove automatiche:
mai quella vera).
"""
import os
import sys
from pathlib import Path

from .i18n import tr


def folder(edition):
    base = os.environ.get("SCANNER_DATI_DIR")
    if base:
        return Path(base)
    local = os.environ.get("LOCALAPPDATA")
    if not local and not sys.platform.startswith("win"):
        local = os.environ.get("XDG_DATA_HOME")        # Linux: ~/.local/share se non c'e'
    root = Path(local) if local else Path.home() / ".local" / "share"
    return root / edition.data_dir


# ------------------------------------------------------------------ DPAPI (Windows)
def _blob_type():
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]
    return Blob


def call(name, data, entropy):
    """CryptProtectData / CryptUnprotectData; `entropy` separa i file."""
    if sys.platform != "win32":
        raise OSError(tr("la cifratura di Windows (DPAPI) non c'è su questo sistema: niente si salva cifrato"))
    import ctypes
    Blob = _blob_type()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    function = getattr(crypt32, name)
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                         ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(Blob)]
    function.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    source_buffer = ctypes.create_string_buffer(data, len(data))
    entropy_buffer = ctypes.create_string_buffer(entropy, len(entropy))
    source = Blob(len(data), ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_char)))
    salt = Blob(len(entropy), ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_char)))
    result = Blob()
    ui_forbidden = 0x01
    if not function(ctypes.byref(source), None, ctypes.byref(salt), None, None, ui_forbidden,
                    ctypes.byref(result)):
        raise OSError(ctypes.get_last_error(), tr("{0} non riuscita").format(name))
    try:
        return ctypes.string_at(result.pbData, result.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(result.pbData, ctypes.c_void_p))
