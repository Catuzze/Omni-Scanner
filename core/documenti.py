"""Salvataggio dei documenti modificabili. Il file esistente resta valido fino alla sostituzione."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def save_json(path, data, *, indent=2, separators=None):
    destination = Path(path)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=destination.parent,
                            prefix=".scanner-", suffix=".tmp", delete_on_close=False) as stream:
        json.dump(data, stream, ensure_ascii=False, indent=indent, separators=separators)
        stream.flush()
        os.fsync(stream.fileno())
        stream.close()  # su Windows il file va chiuso prima di rinominarlo
        os.replace(stream.name, destination)
