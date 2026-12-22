# Omni-Scanner

[Italiano](README.md) · [User guide](docs/manuale-en.md) · [Windows download](https://github.com/Catuzze/Omni-Scanner/releases/latest) · [Report a problem](https://github.com/Catuzze/Omni-Scanner/issues/new/choose)

Omni-Scanner helps automation technicians check Modbus TCP, Modbus RTU and BACnet/IP devices on **64-bit Windows 10 and 11**. Try the built-in Demo without connecting to equipment. The interface is available in English and Italian.

![Overview with simulated devices and recent activity](docs/img/panoramica-en.png)

## Command line, Linux and containers

From 7.33 the `omni` command runs IP scans, Modbus and BACnet reads and writes, simulators and packet capture from PowerShell and bash, with table, JSON or CSV output. It runs on Windows, Linux and in a Docker image; Linux also has the full desktop app, in beta, as a .deb package and an AppImage. See [Command line, Linux and containers](docs/command-line.md).

## Install and try it

1. Under **Assets** in the [latest release](https://github.com/Catuzze/Omni-Scanner/releases/latest), download the file ending in `-Setup.exe`. Check its SHA-256 against the accompanying checksum and run the installer.
2. Choose **English** or **Italiano** in Setup. The app uses that language on first launch and keeps your saved preference on updates. You can change it in the lower left. Open **Modbus**, enable **Demo** and choose **Connect**. Go to **Read registers** and select **Read**.
3. From 7.29, **F1 → Manual** opens the offline PDF in your language. **Ctrl+Shift+T** opens Quick tools for number conversion, Modbus addresses, scaling, comparison and error codes.

**Portable** · Extract the entire `-Portable.zip` into a writable folder and run `OmniScanner.exe`. Keep `_internal` and `portable.flag` next to it. Settings and logs are stored in `Data`. To update, close the app, extract the new ZIP to a fresh folder and transfer only `Data`. Windows-protected data remains tied to the original user and PC. Keep the Data folder private.

## Check measurements

Compare raw registers with decoded values and byte orders. Save field names, types and units in a map. Monitor several devices together, review charts and jump to readings outside your limits. Export samples to CSV.

![Modbus registers and a FLOAT32 interpretation](docs/img/modbus-en.png)

Use line diagnostics to compare errors and response times. Match requests and replies in Bus traffic. The Network section summarizes session hosts and activity. Use the simulators on an isolated bench and only work on equipment you are authorized to manage.

## Review BACnet history

Expand a controller in Explore to inspect objects, units and properties. Compare a temperature trend with the weekly schedule, review calendars and priorities, follow change-of-value notifications and check alarms. Export object lists in EDE format. Before handover, Site check in Tools lists objects out of service, in fault or in alarm and priorities left in use; Writes from file applies many writes from a CSV that is checked first. Besides BACnet/IP, Omni-Scanner can join a BACnet MS/TP bus through an RS-485 adapter.

![BACnet trend log for the simulated office](docs/img/bacnet-en.png)

## Build on Windows

Use 64-bit Python 3.13 and PowerShell from the repository root.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-frontend.txt pytest pyinstaller
python main_qt.py
```

Run `python -m pytest` for the tests. Install Inno Setup 6 and run `.\build.bat` to build the installer under `installer`. Release assets include corresponding source in `source.zip`.

## License and community

Copyright © 2026 Catalin Dodu. [GPL-3.0-only](LICENSE), without warranty to the extent allowed by law. [Third-party components](frontend/assets/licenze/terze-parti.txt) retain their licenses. See [commercial licensing](COMMERCIAL.md), [name and logo](TRADEMARK.md), [contribution guidelines](CONTRIBUTING.md) and the [CLA](CLA.md) for external contributions.

[Support development on Ko-fi](https://ko-fi.com/catalindodu). Donations are optional. All features remain free.
