"""Ingresso della riga di comando: `omni` (o `omni-scanner`, `python -m omni_cli`).

Ogni gruppo di comandi sta in un modulo con register(subparsers): aggiunge il suo parser e
mette in `func` una funzione func(args) -> codice di uscita."""
import argparse
import importlib
import locale
import os
import sys

from core import i18n, piattaforma
from core.i18n import tr
from omni_cli import output

MODULES = (
    "omni_cli.scan_cmd",
    "omni_cli.modbus_cmd",
    "omni_cli.bacnet_cmd",
    "omni_cli.sim_cmd",
    "omni_cli.capture_cmd",
)


def _version():
    from core.version import VERSION
    return VERSION


def _system_language():
    for name in ("OMNI_LANG", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name, "")
        if value:
            return "it" if value.lower().startswith("it") else "en"
    try:
        code = locale.getlocale()[0] or ""
    except ValueError:
        code = ""
    return "it" if code.lower().startswith("it") else "en"


def _language_from(argv):
    for i, arg in enumerate(argv):
        if arg == "--lang" and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--lang="):
            return arg.split("=", 1)[1]
    return _system_language()


class _Parser(argparse.ArgumentParser):
    """Parser senza abbreviazioni: `--y` non vale `--yes`. add_subparsers crea i sotto-parser con la
    stessa classe, cosi' vale per tutti (ogni nuovo gruppo di comandi compreso)."""

    def __init__(self, *args, **kwargs):
        kwargs["allow_abbrev"] = False
        super().__init__(*args, **kwargs)


def _common(defaults):
    """--format e --lang. Nei sotto-comandi senza valori di partenza (SUPPRESS): cosi'
    `omni --format json scan ...` non viene coperto dal valore di partenza del sotto-comando."""
    common = _Parser(add_help=False)
    common.add_argument("--format", choices=output.FORMATS,
                        default="table" if defaults else argparse.SUPPRESS,
                        help=tr("uscita: table (persone), json (script), csv (Excel)"))
    common.add_argument("--lang", choices=i18n.LANGUAGES,
                        default=None if defaults else argparse.SUPPRESS, help=tr("lingua dei messaggi"))
    return common


def build_parser():
    common = _common(defaults=False)
    parser = _Parser(
        prog="omni", parents=[_common(defaults=True)],
        description=tr("Omni-Scanner da riga di comando: Modbus, BACnet/IP e rete."))
    parser.add_argument("--version", action="version", version=f"Omni-Scanner {_version()}")
    sub = parser.add_subparsers(dest="command", metavar=tr("comando"))
    for name in MODULES:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name == name:  # gruppo non ancora presente
                continue
            raise
        module.register(sub, common)
    return parser


def main(argv=None):
    piattaforma.restore_environment()
    argv = list(sys.argv[1:] if argv is None else argv)
    i18n.set_language(_language_from(argv))
    for stream in (sys.stdout, sys.stderr):
        try:
            # verso un file o un altro programma sempre UTF-8 (su Windows sarebbe cp1252)
            stream.reconfigure(encoding=None if stream.isatty() else "utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return output.EXIT_OK if exc.code in (0, None) else output.EXIT_USAGE
    if not getattr(args, "func", None):
        parser.print_help(sys.stderr)
        return output.EXIT_USAGE
    try:
        return int(args.func(args) or 0)
    except output.CliError as exc:
        output.info(tr("errore: {0}").format(exc))
        return exc.code
    except PermissionError as exc:
        output.info(tr("permesso negato: {0}").format(exc))
        return output.EXIT_PERMISSION
    except KeyboardInterrupt:
        output.info(tr("interrotto"))
        return 130
    except BrokenPipeError:
        # chi legge l'uscita (head, Select-Object -First) ha chiuso prima della fine: non e' un errore
        try:
            sys.stdout = open(os.devnull, "w")
        except OSError:
            pass
        return output.EXIT_OK
