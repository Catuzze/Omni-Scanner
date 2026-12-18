# Omni-Scanner Lab — quick start

The Lab is a **simulation bench**: fake BMS devices (today two Modbus TCP pumps) with a web panel, so you
can try Omni-Scanner and your own tools without touching a real plant. It is simulation only: it does not
connect to any plant and makes no outgoing connections.

## Requirements

- Docker (Docker Desktop on Windows and macOS, or Docker Engine on Linux) with Compose.
- Or just Python 3.13 and `pymodbus` (see "Without Docker").

## Start, status, stop

From the repository folder:

```
docker compose -f compose.lab.yaml up -d --build   # build and start
docker compose -f compose.lab.yaml ps              # status: it must become "healthy"
docker compose -f compose.lab.yaml down            # stop and remove the container
```

The panel is at **http://127.0.0.1:8080**. The Modbus TCP server is at **127.0.0.1:5020**.
On stop or restart the devices start again from their initial values (pumps stopped): nothing is saved
to disk.

## Starting bench

Two pumps: **Modbus ID (slave) 1 and 2**, each with its own values. You can mount your own bench JSON
read-only: see the commented lines in `compose.lab.yaml` (`--bench /banchi/mio.json`).

## Pump map

**Zero-based** addresses (protocol offsets). In brackets the "numbered" notation (00001, 10001, 30001,
40001).

| Table | Address | Notation | Point | Access |
|---|---|---|---|---|
| Coil | 0 | 00001 | Run command | read/write |
| Discrete input | 0 | 10001 | Run feedback | read only |
| Discrete input | 1 | 10002 | Simulated fault | read only |
| Holding register | 0 | 40001 | Speed request (0–1000 = 0.0–100.0 %) | read/write |
| Input register | 0 | 30001 | Actual speed (0.1 %) | read only |

An address not listed does not exist (Modbus exception 02); a value outside 0–1000 is rejected
(exception 03).

## Reference test: the pump starts after 2 seconds

With the Lab running, in another terminal (`omni` CLI installed; from the sources write `python3 -m omni_cli` instead of `omni`. Port 5020, slave = pump 1):

```
# 1. speed request 75.0 % (raw 750)
omni modbus write --host 127.0.0.1 --port 5020 --slave 1 --table holding --address 0 --value 750 --yes
# 2. run command
omni modbus write --host 127.0.0.1 --port 5020 --slave 1 --table coils --address 0 --value 1 --yes
# 3. right after: feedback 0 and speed 0 (the pump is starting)
omni modbus read --host 127.0.0.1 --port 5020 --slave 1 --table discrete --address 0 --count 2
omni modbus read --host 127.0.0.1 --port 5020 --slave 1 --table input --address 0
# 4. after 2 seconds: feedback 1 and speed 750
omni modbus read --host 127.0.0.1 --port 5020 --slave 1 --table discrete --address 0 --count 2
omni modbus read --host 127.0.0.1 --port 5020 --slave 1 --table input --address 0
```

Now the **"Failure to start"** fault (shown as «Mancata partenza» in the Italian panel):

1. Stop the pump: write 0 to coil 0.
2. In the panel, on Pump 1, arm the "Failure to start" fault.
3. Write 1 to coil 0 again and read after 2 seconds: feedback 0, speed 0, **simulated fault 1** (discrete
   input 1); the command stays 1.
4. With the fault latched a new start is blocked, even after disarming the mode.
5. **Reset**: from the panel (pump reset or global). It clears the fault, the armed modes and the forcings,
   and restores the initial values.

The panel also shows the request log (reads, writes, rejections) and lets you force a value the client
reads or take the device offline (the client times out).

## Without Docker

From the repository, with Python 3.13 and `pip install "pymodbus>=3.14,<4"`:

```
python -m omni_lab
```

By default the panel is on 127.0.0.1:8080 and Modbus on 127.0.0.1:5020. Options: `--bench FILE`,
`--http HOST:PORT`, `--modbus HOST:PORT`, `--lang it|en`.

## Security

- Ports are published **on 127.0.0.1 only**: just your own PC can reach them. Inside the container the Lab
  listens on 0.0.0.0 (the only way to be reached), but the port publication decides who sees it.
- The container runs unprivileged (user 1000, read-only filesystem, no capabilities, no Docker socket,
  its own network).
- Modbus has **no authentication**. To open it to another machine on an **isolated bench LAN**, change
  `"127.0.0.1:5020:5020"` in `compose.lab.yaml` to `"5020:5020"` (all adapters) or
  `"192.168.1.50:5020:5020"` (one adapter). **Do not do this on production networks**: anyone on the network
  could read and write the fake registers and mistake them for real devices. The panel (8080) checks the
  Host header: keep it on 127.0.0.1.

## L1 limits

- Modbus TCP only (BACnet/IP comes later) and only the "pump" behavior.
- Point types: bool and uint16. No speed ramp: the actual speed follows the request immediately.
- No state saved: every start begins from scratch.
- With Docker Desktop on Windows and macOS the port published on 127.0.0.1 is reachable from the PC, not
  from other machines, until you open it as described above.
