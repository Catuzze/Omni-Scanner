# Command line, Linux and containers (7.33, beta)

The `omni` command (also `omni-scanner`) runs the app's checks from PowerShell and bash: IP scan, Modbus TCP and RTU, BACnet/IP, simulators and packet capture. It works on Windows 10 and 11 and on Linux, including inside a container. Linux also has the full desktop app, in beta.

## Install

| System | How |
| --- | --- |
| Windows | `omni.exe` sits next to `OmniScanner.exe` in both the installer and the portable package. Setup offers **Add omni to the PATH** (unticked by default). |
| Ubuntu 22.04 or later, Debian 12 or later (beta) | the `omni-scanner_<version>_amd64.deb` package: `sudo apt install ./omni-scanner_*_amd64.deb`. The app is in the menu and `omni` in the terminal. |
| Other 64-bit distributions with glibc 2.35 or later (beta) | the `Omni-Scanner-<version>-x86_64.AppImage` file: make it executable (`chmod +x`) and open it, nothing to install. |
| Linux, command line only | `pipx install .` from the source folder, with Python 3.13: no Qt, a few MB. |
| Container | `docker build -t omni-scanner .`, then `docker run --rm omni-scanner --help`. |

The AppImage contains the command line too: `./Omni-Scanner-<version>-x86_64.AppImage omni scan 192.168.1.0/24`. Called through a link named `omni`, it needs only the command:

```bash
sudo ln -s "$PWD"/Omni-Scanner-*-x86_64.AppImage /usr/local/bin/omni
```

Without FUSE (for example in a container) add `--appimage-extract-and-run` right after the file name. On a server without a display use `omni` only.

Command names: pip and pipx install `omni` and `omni-scanner` (the same command); the Windows installer and portable package ship only `omni.exe`; from source use `python -m omni_cli`.

## Commands

```bash
omni scan 192.168.1.0/24 --ports 502,47808
omni modbus read --host 192.168.1.20 --slave 1 --table holding --address 0 --count 2 --type float32
omni modbus write --host 192.168.1.20 --table holding --address 10 --value 21.5 --type float32
omni bacnet whois --interface 192.168.1.10/24 --details
omni bacnet read 1234 analog-value,3 --interface 192.168.1.10/24
omni sim modbus --interface 127.0.0.1 --port 5020
omni capture -i eth0 -f "udp port 47808" -s 60 -o bacnet.pcap
```

`omni <command> --help` lists every option; `--lang en` or `--lang it` picks the message language.

- **Output**: `--format table` (default), `json` for scripts, `csv` for Excel. Values are never rounded. Progress and messages go to stderr, results to stdout.
- **Writes** ask for confirmation. From a script without a terminal they need `--yes`.
- **Simulators** listen only on the interface you name with `--interface`. Use them on an isolated bench.
- **Capture to another program**: `sudo omni capture -i eth0 --out - | gzip > bacnet.pcap.gz` sends PCAP to stdout.
- **Exit codes**: 0 success, 1 device error or timeout, 2 usage error or missing confirmation, 3 missing system permission, 130 interrupted.

## Linux permissions

Do not start the app with `sudo`: it asks for the administrator password only when needed.

- **Serial port**: add your user to the `dialout` group (`sudo usermod -aG dialout $USER`; on Arch and openSUSE it may be another group, the app tells you which), then log out and back in.
- **Capture**: in the app press Start and confirm with the password in the system window. From the terminal use `sudo omni capture`. The packages include libpcap; with pipx install it yourself (`sudo apt install libpcap0.8`).
- **Simulator IP addresses**: the app adds them to the adapter with the same password request. They disappear on restart, or when you remove them from the app.
- **Updates**: the AppImage downloads the new version and replaces itself. With the .deb the app opens the releases page.
- **Modbus server**: ports below 1024 need root; use 5020.
- **Not available on Linux**: opening EC-gfxProgram and remembered Distech access.

## Containers

`compose.yaml` starts a test lab; the process in the container runs as an unprivileged user (1000).

- **Modbus** (always): `docker compose up --build` starts a simulated Modbus TCP server. Inside the container it listens on `0.0.0.0`, but the port is published only on your PC (`127.0.0.1:5020`): try `omni modbus read --host 127.0.0.1 --port 5020 --address 3`. To open it on a bench LAN on purpose, change the `ports` line to `"5020:5020"` (all adapters) or `"192.168.1.50:5020:5020"` (one adapter). The simulator has no authentication: use an isolated network only.
- **BACnet** (separate): it is in the `bacnet` profile and never starts by itself. Copy `.env.example` to `.env`, set `OMNI_BACNET_INTERFACE=IP/MASK` to the bench adapter (for example `192.168.1.50/24`) and run `docker compose --profile bacnet up --build`. Without the variable the service stops at once with a clear message (exit code 2).
- **BACnet limits**: Who-Is is a broadcast and does not cross Docker's bridge network, so the service uses `network_mode: host`, which works on Linux only. With Docker Desktop on Windows or macOS the "host network" is the virtual machine's, and Who-Is does not find the devices of the plant: use `omni` installed on the PC there.
- A serial port is passed with `--device /dev/ttyUSB0`.

## Non-finite values in JSON

JSON output is always standard: never `NaN` or `Infinity`. A non-finite value (for example a FLOAT32 with registers `0x7FC0 0x0000`) becomes `"value": null`, and `"status"` says which one it was: `"NaN"`, `"+Inf"` or `"-Inf"`.

- Modbus reads always carry `status`: `"ok"` for normal values, so the schema never changes between rows. This also holds for `--watch` (one JSON line per read) and CSV (a `status` column).
- Integers (64-bit too), raw registers (`raw`), key names and nesting are unchanged.
- CSV and table write `NaN`, `+Inf`, `-Inf`.
- `--lang` changes only the stderr messages, never JSON keys or values.

**Modbus writes**: the value must fit the type (`uint16` 0..65535, `int16` -32768..32767, likewise for 32 and 64 bit). Decimal, hex (`0xFFFF`) and binary (`0b101`) mean what you type: `0xFFFF` as `int16` is 65535, so it is rejected (use `-1`). With several values, if one is wrong nothing is written (exit 2, before confirmation and connection). Option abbreviations do not exist: write `--yes` in full (`-y` in BACnet).
