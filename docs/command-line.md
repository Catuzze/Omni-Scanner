# Command line, Linux and containers (7.32, beta)

The `omni` command (also `omni-scanner`) runs the app's checks from PowerShell and bash: IP scan, Modbus TCP and RTU, BACnet/IP, simulators and packet capture. It works on Windows 10 and 11 and on Linux, including inside a container. The Linux desktop app is a beta.

## Install

| System | How |
| --- | --- |
| Windows | `omni.exe` sits next to `OmniScanner.exe` in both the installer and the portable package. Setup offers **Add omni to the PATH** (unticked by default). |
| Linux, command line only | `pipx install .` from the source folder: no Qt, a few MB. |
| Linux, full app (beta) | the `Omni-Scanner-<version>-x86_64.AppImage`, or `pip install .[gui]` and `python3 main_qt.py`. |
| Container | `docker build -t omni-scanner .`, then `docker run --rm omni-scanner --help`. |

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
- **Exit codes**: 0 success, 1 device error or timeout, 2 usage error or missing confirmation, 3 missing system permission, 130 interrupted.

## Linux permissions

Serial ports need the `dialout` group (`sudo usermod -aG dialout $USER`, then log in again). Capture needs `libpcap0.8` and either `sudo` or `sudo setcap cap_net_raw,cap_net_admin=eip <executable>`. Ports below 1024 need root: use 5020 for the Modbus server. Not available on Linux: simulator IP aliases, opening EC-gfxProgram, remembered Distech access and automatic updates (the app links to the releases page instead).

## Containers

`compose.yaml` starts a lab with a simulated Modbus TCP server and a BACnet simulator. BACnet discovery uses broadcast, so Who-Is works only with host networking on Linux. Docker Desktop on Windows keeps the container network separate: use `omni.exe` there.
