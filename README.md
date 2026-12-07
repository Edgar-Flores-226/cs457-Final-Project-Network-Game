# Connect Four over TCP - CS 457 Final Project

**Student:** Edgar Flores
**Course:** CS 457 - Computer Networks and the Internet, Colorado State University
**Repository:** <https://github.com/Edgar-Flores-226/cs457-Final-Project-Network-Game>

A two-player, command-line **Connect Four** game played over TCP. A multi-threaded server hosts one match at a time, validates every move, enforces turns and keeps the score. Two clients connect by **DNS name** (`server.flores.edu`), take turns dropping discs into a 7x6 board and see each other's moves in real time. If a player's connection drops mid-game, the server keeps the board, turn and scores for 60 seconds and the player can rejoin and continue with **no loss of state**.

The application protocol is a custom, length-prefixed JSON protocol called **C4P v1**, designed to be read in Wireshark.

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Quick start (one machine)](#quick-start-one-machine)
- [Running in the CML lab](#running-in-the-cml-lab)
- [Command-line flags](#command-line-flags)
- [How to play](#how-to-play)
- [Disconnect and reconnect](#disconnect-and-reconnect)
- [Tests](#tests)
- [Repository layout](#repository-layout)
- [Sprint deliverables](#sprint-deliverables)
- [Video walkthrough](#video-walkthrough)
- [Known limitations](#known-limitations)

## Features

- Raw TCP sockets, Python standard library only (no `pip install`).
- C4P v1: 4-byte big-endian length prefix + UTF-8 JSON body, 9 message types, 14 error codes, 4096-byte frame limit.
- Threaded server (one thread per connection, one `STATE_LOCK`), event-driven, no polling.
- Server-side FSM (`WAITING_FOR_PLAYERS`, `PLAYER_TURN`, `WAITING_RECONNECT`, ...) with every transition logged by ID (T1-T20).
- All moves validated on the server: turn order, column range, full columns, win and draw detection.
- Scores kept in server memory across matches.
- Stateful reconnect with a 60-second grace period (`STATE_RESUME`).
- Works through a Cisco CML network with 1 router, 3 subnets, DHCP and DNS, and under link impairment (100 ms latency, 20 ms jitter, 5 % loss).

## Requirements

| Item   | Requirement                                              |
| :----- | :------------------------------------------------------- |
| Python | 3.9 or newer (developed on 3.9.25, also tested on 3.12)  |
| Packages | None. Standard library only                            |
| OS     | Linux, macOS or Windows (the lab nodes run Alpine Linux) |

Optional for development: `flake8` (style check, 79 columns).

## Quick start (one machine)

```bash
git clone https://github.com/Edgar-Flores-226/cs457-Final-Project-Network-Game.git
cd cs457-Final-Project-Network-Game

# Terminal 1 - server (listens on 0.0.0.0)
python3 server.py -p 8080

# Terminal 2 - player 1
python3 client.py -i localhost -p 8080 -a Alice

# Terminal 3 - player 2
python3 client.py -i localhost -p 8080 -a Bob
```

The first client waits in the lobby. When the second connects, the game starts and Alice (`X`) moves first.

## Running in the CML lab

Topology (exported as `sprint_4_topology.yaml`): one router **R1** and three subnets.

| Node       | Subnet | Address                      | Role                                                         |
| :--------- | :----- | :--------------------------- | :----------------------------------------------------------- |
| EF-Client1 | A      | `192.168.10.0/24` (via DHCP) | Player 1 client                                              |
| EF-Client2 | B      | `192.168.11.0/24` (via DHCP) | Player 2 client                                              |
| EF-Server  | C      | `192.168.20.100/24`          | Game server                                                  |
| EF-R1      | A, B, C | `Gi0/1` `.10.1`, `Gi0/2` `.11.1`, `Gi0/3` `.20.1` | Default gateway, DHCP server for A and B, DNS server (`server.flores.edu` -> `192.168.20.100`) |

```bash
# on EF-Server
git clone https://github.com/Edgar-Flores-226/cs457-Final-Project-Network-Game.git
cd cs457-Final-Project-Network-Game
python3 server.py -p 8080

# on EF-Client1
python3 client.py -i server.flores.edu -p 8080 -a Alice

# on EF-Client2
python3 client.py -i server.flores.edu -p 8080 -a Bob
```

Notes:

- The server node's IP, route and `/etc/resolv.conf` (`nameserver 192.168.20.1`) are not persistent in CML. Set them again after a restart.
- `ping server.flores.edu` can fail on Alpine nodes because their resolver also asks for an IPv6 (AAAA) record that R1 does not have. `ping -4 server.flores.edu`, `nslookup` and the game itself (IPv4 lookup) work.
- Link impairment for Sprint 5 is applied to the R1 `Gi0/3` link (100 ms latency, 20 ms jitter, 5 % loss).

## Command-line flags

### `server.py`

| Flag           | Required | Meaning                                              |
| :------------- | :------- | :--------------------------------------------------- |
| `-p`, `--port` | yes      | TCP port to listen on (1024-65535)                   |
| `--debug`      | no       | Log every frame (header and body) sent and received  |
| `-h`, `--help` | no       | Show help                                            |

### `client.py`

| Flag            | Required | Meaning                                                              |
| :-------------- | :------- | :------------------------------------------------------------------- |
| `-i`, `--host`  | yes      | Server DNS name or IP address (for example `server.flores.edu`)      |
| `-p`, `--port`  | yes      | Server TCP port (1024-65535)                                         |
| `-a`, `--alias` | no       | Player name, 1-16 letters, digits or underscores (asked if omitted)  |
| `--debug`       | no       | Log every frame                                                      |
| `-h`, `--help`  | no       | Show help                                                            |

## How to play

- Columns are numbered **1-7** from left to right. A disc falls to the lowest empty row, like real Connect Four.
- On your turn type a column number. Type `q` to quit (this forfeits the game).
- Four in a row (horizontal, vertical or diagonal) wins. A full board is a draw.
- After each game the score table is shown. Scores last as long as the server process runs.

## Disconnect and reconnect

| What happens to a player                              | What the server does                                                                  |
| :---------------------------------------------------- | :------------------------------------------------------------------------------------ |
| Types `q` (intentional quit)                          | The opponent wins by forfeit immediately                                              |
| Presses **Ctrl+C**, closes the terminal, or the link dies (abrupt drop) | Logs `ConnectionResetError` / EOF, marks the player `TEMPORARILY_DISCONNECTED`, pauses the game (`WAITING_RECONNECT`) and tells the opponent |
| Re-runs `client.py` with the **same alias** within 60 s | Re-binds the seat, sends `STATE_RESUME`; board, turn and scores are unchanged       |
| Does not return within 60 s                           | The opponent wins by forfeit                                                          |

To rejoin, run the same command again, for example:

```bash
python3 client.py -i server.flores.edu -p 8080 -a Alice
```

The client prints this command when it is interrupted.

## Tests

```bash
python3 -m unittest discover tests      # 149 tests, about 16 s
python3 -m flake8 --max-line-length 79  # optional style check
```

Demo scripts that play full games and write readable logs:

```bash
python3 scripts/run_demo.py             # normal game      -> logs/gameplay_log.txt
python3 scripts/run_reconnect_demo.py   # drop and rejoin  -> logs/reconnect_log.txt
```

## Repository layout

```text
server.py                  Server: accept loop, threads, STATE_LOCK, matchmaking, reconnect timers
client.py                  Client: DNS resolution, game UI, Ctrl+C abort, rejoin hint
framing.py                 4-byte length-prefix framing (recv_exact, read_frame, send_frame)
protocol.py                Constants, error codes, message parsing and validation
messages.py                Builders for every message type
game_fsm.py                Connect Four rules, State enum, allowed transitions (T1-T20)
cli.py                     Shared argparse validators
tests/                     149 unit, integration and end-to-end tests
scripts/                   run_demo.py, run_reconnect_demo.py
logs/                      gameplay_log.txt, reconnect_log.txt
docs/                      Run guide, sequence diagrams, AI prompt log, Sprint 4 report, DNS capture, images
README.md                  This file
sprint_0_sow.md            Sprint 0  Statement of Work
sprint_1_protocol.md       Sprint 1  Application protocol blueprint (+ Sprint 5 addendum)
sprint_1_fsm.md            Sprint 1  Finite state machine specification (+ Sprint 5 addendum)
sprint_2_concurrency.md    Sprint 2  Concurrency and game behavior design (+ Sprint 5 addendum)
sprint_4_topology.yaml     Sprint 4  Exported CML topology
sprint_5_report.md         Sprint 5  Combined report (Part A impairment and reconnect, Part B design and retrospective)
sprint_5_degraded_network.pcap   Sprint 5  Wireshark capture under link impairment
```

## Sprint deliverables

| Sprint | Deliverable                                                         | Where                                                      |
| :----- | :------------------------------------------------------------------ | :--------------------------------------------------------- |
| 0      | Statement of Work                                                   | `sprint_0_sow.md`                                          |
| 1      | Protocol blueprint, FSM, AI prompting strategy                      | `sprint_1_protocol.md`, `sprint_1_fsm.md`, `docs/ai_prompts.md` |
| 2      | Concurrency design, sequence diagrams                               | `sprint_2_concurrency.md`, `docs/sequence_diagram.md`      |
| 3      | Client and server, tests, logs                                      | `client.py`, `server.py`, `tests/`, `logs/`, `docs/sprint_3_run_guide.md` |
| 4      | CML 1-router topology, DHCP, DNS, DNS capture                       | `sprint_4_topology.yaml`, `docs/sprint_4_network_report.md`, `docs/sprint_4_dns_lookup.pcap` |
| 5      | Link degradation, stateful reconnect, report, capture, video        | `sprint_5_report.md`, `sprint_5_degraded_network.pcap`, video below |

## Video walkthrough

Sprint 5 video (10 minutes maximum, own voice): **TODO: paste the video link here** (or see `sprint_5_video_walkthrough.mp4` if it is committed).

## Known limitations

- One match at a time; a third client gets `GAME_FULL`.
- Scores live in server memory and are lost when the server restarts.
- A rejoin is identified by alias and client IP address only; there is no password or session token.
- Lab node network settings are not persistent across a CML node restart.
