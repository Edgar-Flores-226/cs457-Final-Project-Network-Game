# Sprint 5 Report - Degraded Network and Stateful Reconnect
 
**Course:** CS 457, Colorado State University
**Student:** Edgar Flores
**Project:** Connect Four over TCP (C4P v1 protocol)
**Repository:** <https://github.com/Edgar-Flores-226/cs457-Final-Project-Network-Game>
 
---
 
## Part A - Network Evidence
 
### A.1 Link impairment (CML)
 
The impairment is applied to the R1 `Gi0/3` <-> EF-Server link, the path every
game packet crosses.
 
| Parameter | Required     | Configured |
| --------- | ------------ | ---------- |
| Latency   | 100-250 ms   | 100 ms     |
| Jitter    | about 20 ms  | 20 ms      |
| Loss      | 5-10 %       | 5 %        |
 
<!-- ![Link Condition settings in CML](screenshots/link_condition.png) -->
<img src="docs/images/sprint_5_link_condition.png" alt="Figure A.1 CML Link Conditioning on R1 Gi0/3 to EF-Server." width="70%">

_Figure A.1 - CML Link Conditioning on R1 Gi0/3 to EF-Server._
 
Sanity check from the client: `ping -4 -c 2 server.flores.edu` returned
198-232 ms round trips. That is two crossings of the 100 ms link (about 200 ms)
plus jitter, so the impairment is active.
 
Name resolution still works under impairment: the clients connect with
`python3 client.py -i server.flores.edu -p 8080 -a <alias>` and print
`Connected to server.flores.edu (192.168.20.100:8080).`
 
### A.2 Wireshark evidence
 
Capture file: `sprint_5_degraded_network.pcap` (195 packets), taken on the
R1 `Gi0/3` link while a full game and one reconnect were played.
 
Each figure shows the Wireshark filter in the filter bar and the annotated
frame.
 
#### Retransmissions - `tcp.analysis.retransmission`
 
The filter matches 4 of 195 packets (2.1 %): frames 30, 166, 181 and 182. Frames 30, 166 and 181 are game `STATE_UPDATE` segments that the server (`192.168.20.100:8080`) had to send again to a client; frame 182 is a retransmitted `FIN, ACK`.
 
<!-- ![Retransmissions](screenshots/wireshark_retransmission.png) -->
<img src="docs/images/sprint_5_wireshark_retransmission.png" alt="Figure A.2 - Annotated Wireshark capture showing TCP retransmissions." width="70%">
 
_Figure A.2 - Frame 30 (server to Alice, `Seq=359 Len=249`) is flagged `[TCP Retransmission]`. The payload is the same JSON `STATE_UPDATE` sent again._
 
Why it happens: with 5 % random loss, some data segments (or their ACKs) never
arrive. TCP's retransmission timer (RTO) fires and the sender resends the same
bytes. The game does not see this. It only sees a slightly slower move.
 
#### Duplicate ACKs and out-of-order - `tcp.analysis.duplicate_ack`
 
The filter matches 3 of 195 packets: frames 158, 180 and 185. Frame 180 (`Ack=5418`, with SACK blocks `SLE/SRE`) is followed by the server's retransmission of `Seq=5418` in frame 181, the classic duplicate-ACK-then-retransmit pattern.
 
<!-- ![Duplicate ACKs](screenshots/wireshark_duplicate_ack.png) -->
<img src="docs/images/sprint_5_wireshark_duplicate_ack.png" alt="Figure A.3 - Annotated Wireshark capture showing a TCP duplicate ACK." width="70%">

_Figure A.3 - Frame 158 is flagged `[This is a TCP duplicate ack]` and is a duplicate of the ACK in frame 137: the receiver repeats `Ack=4550` because it is still waiting for a missing byte._
 
Why this is rare in this game: a duplicate ACK needs at least one segment
arriving **behind** a gap. Connect Four is turn-based and each message is a
single small frame, so there is almost never a second segment in flight to
trigger one. They showed up only when several segments were close together
(the reconnect state resume and the burst around it).
 
#### Timeouts and round-trip time - `tcp.analysis.ack_rtt > 0.1`
 
57 of 195 packets (29.2 %) show an ACK RTT above 100 ms. Frame 155 is the server's `STATE_RESUME` to Alice after she rejoined; its ACK took 107.165 ms, and the connection's handshake `iRTT` is 205.914 ms, which is about 100 ms each way.
 
<!-- ![High RTT](screenshots/wireshark_rtt.png) -->
<img src="docs/images/sprint_5_wireshark_rtt.png" alt="Figure A.4 - Annotated Wireshark capture showing RTT above 100 ms." width="70%">

_Figure A.4 - Frame 155 (`STATE_RESUME`): `The RTT to ACK the segment was: 107.165000 milliseconds` and `iRTT: 205.914000 milliseconds`, caused by the injected 100 ms one-way latency._
 

 
### A.3 Abrupt disconnection and stateful reconnect
 
**How the drop is produced.** Pressing Ctrl+C on a client runs
`GameClient.abort_connection()`. It sets `SO_LINGER` to `(1, 0)` and closes the
socket, so the OS sends a TCP **RST** and **no DISCONNECT message** is sent.
From the server's point of view this is a crash. Typing `q` is different: it
sends DISCONNECT, which is an intentional quit and forfeits immediately.
 
**What the server does (FSM).**
 
1. `recv` fails with `ConnectionResetError` (`[Errno 104] Connection reset by
   peer`) or EOF.
2. The seat is marked `TEMPORARILY_DISCONNECTED`; the board, turn order, move
   number and scores stay in memory (T16: `PLAYER_TURN -> WAITING_RECONNECT`).
3. The opponent receives a `STATE_UPDATE` with a `notice` saying the game is
   paused.
4. A `threading.Timer` holds the seat for `RECONNECT_GRACE_S = 60` seconds.
5. The player re-runs `python3 client.py -i server.flores.edu -p 8080 -a
   <same alias>`. The server re-binds the seat (T17) and sends `STATE_RESUME`
   to both players.
6. If 60 s pass, the timer forfeits the match (T18).
 
**Server log (real run, `logs/reconnect_log.txt`):**
 
```text
05:11:22 INFO [client-127.0.0.1:37388] move 3: Player_1 (Alice) -> column 4 (row 4)
05:11:22 INFO [client-127.0.0.1:37402] Player_2 (Bob) closed the connection (EOF)
05:11:22 INFO [client-127.0.0.1:37402] Player_2 (Bob) is TEMPORARILY_DISCONNECTED; holding the game for 60 s
05:11:22 INFO [client-127.0.0.1:37402] PLAYER_TURN -> WAITING_RECONNECT (T16)
05:11:23 INFO [client-127.0.0.1:37404] Player_2 (Bob) reconnected from ('127.0.0.1', 37404)
05:11:23 INFO [client-127.0.0.1:37404] WAITING_RECONNECT -> PLAYER_TURN (T17)
05:11:23 INFO [client-127.0.0.1:37404] move 4: Player_2 (Bob) -> column 5 (row 4)
```
 
**Lab run (CML, impaired link, the same game as the capture and screenshots).** Alice (`192.168.10.2`, source port 44280) pressed Ctrl+C after move 16. The server's log:

```text
18:02:28 INFO    [client-192.168.11.2:60940] move 16: Player_2 (Bob) -> column 2 (row 3)
18:02:33 WARNING [client-192.168.10.2:44280] connection lost (Player_1 (Alice)): [Errno 104] Connection reset by peer
18:02:33 INFO    [client-192.168.10.2:44280] Player_1 (Alice) is TEMPORARILY_DISCONNECTED; holding the game for 60 s
18:02:33 INFO    [client-192.168.10.2:44280] PLAYER_TURN -> WAITING_RECONNECT (T16)
18:02:59 INFO    [client-192.168.10.2:48602] Player_1 (Alice) reconnected from ('192.168.10.2', 48602)
18:02:59 INFO    [client-192.168.10.2:48602] WAITING_RECONNECT -> PLAYER_TURN (T17)
18:03:09 INFO    [client-192.168.10.2:48602] move 17: Player_1 (Alice) -> column 3 (row 3)
18:03:22 INFO    [client-192.168.10.2:48602] move 19: Player_1 (Alice) -> column 4 (row 2)
18:03:22 INFO    [client-192.168.10.2:48602] GAME OVER: WIN winner=Player_1 scores={'Player_1': 1, 'Player_2': 0}
```

The server caught `ConnectionResetError` (`[Errno 104]`) without crashing, held the seat for 26 s (inside the 60 s grace period), and Alice rejoined from a new source port (48602). The game then continued with move 17 and ended with a normal win, so no board, turn or score state was lost. The same connections appear in the capture: port 44280 (frame 30 retransmission), port 60940 (Bob, frame 158 duplicate ACK) and port 48602 (frame 155 `STATE_RESUME`).

<!-- ![Server console during drop and rejoin](screenshots/server_console_reconnect.png) -->
<img src="docs/images/sprint_5_server_console_reconnect.png" alt="Figure A.5 - Server console during the drop and rejoin." width="70%">
 
_Figure A.5 - Server console from the lab run._
 
<br>
**Client 1 (the dropped player):** shows
`Interrupted - connection dropped (no quit message sent).` followed by the
printed rejoin command, then after rejoin
`=== Reconnected! You are Player_1 (X) vs Bob - your game continues (move 16). ===`.
 
<!-- ![Dropped client and rejoin](screenshots/client_dropped_rejoin.png) -->
<img src="docs/images/sprint_5_client_dropped_rejoin.png" alt="Figure A.6 - Client 1 after Ctrl+C and rejoin." width="70%">

_Figure A.6 - Client 1 (Alice): Ctrl+C, then the rejoin._
 
<br>
**Client 2 (the opponent):** shows
`*** Player_1 (Alice) disconnected. Waiting for reconnect (60 s)... ***` and
later `=== Alice reconnected - the game resumes. ===`.
 
<!-- ![Opponent view](screenshots/client_opponent_view.png) -->
<img src="docs/images/sprint_5_client_opponent_view.png" alt="Figure A.7 - Client 2 sees the pause and the resume." width="70%">

_Figure A.7 - Client 2 (Bob): the pause notice, then the resume._
 
<br>
**No loss of state.** After `STATE_RESUME` the board, whose turn it is, the
move number and the scores are identical to before the drop:
 
| Item        | Before the drop | After `STATE_RESUME` |
| ----------- | --------------- | -------------------- |
| Board       | 3 rows filled (bottom `XOXOXOX`, next `OXOXOXO`, then `XO.....`) | identical |
| Turn        | Player_1 (Alice)  | `next_turn: Player_1` |
| Move number | 16              | `move_number: 16`    |
| Scores      | Alice 0, Bob 0  | `{Player_1: 0, Player_2: 0}` |

The `STATE_RESUME` itself is in the capture (frame 155, TCP stream to `192.168.10.2`): its JSON shows `next_turn`, `move_number`, `scores` and `last_move`.
 
Automated proof: `tests/test_reconnect.py` and `tests/test_ctrl_c.py`
(149 tests pass with `python3 -m unittest discover tests`).
 
**Seat hijacking.** A rejoin is accepted only when the `CONNECT` carries the dropped player's alias **and** comes from the same client IP address, and only while that seat is `TEMPORARILY_DISCONNECTED`. A different alias, or the right alias from another address, gets fatal `ERROR GAME_FULL`; a player who is still connected cannot be replaced (`tests/test_reconnect.py`, `RefusalTests`). There is still no password or token, so someone behind the same IP who guesses the alias during the 60 s window could rejoin. A session token issued in `GAME_START` would close that.

---
 
## Part B - Design Rationale and Retrospective
 
### B.1 Threads vs selectors
 
I chose **one daemon thread per connection** (Option A), with a main thread that
only runs `accept()`.
 
| Concern             | Threads (chosen)                                                                 | `selectors` (alternative)                                                    |
| ------------------- | -------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| Resource overhead   | One stack per thread. Fine for 2 players plus a few extra connections.           | One thread total; lowest memory.                                             |
| Context switching   | OS switches between threads; negligible for a turn-based game.                   | None. A single loop dispatches ready sockets.                                |
| Shared state        | Needs a mutex. I use a single `STATE_LOCK` and `*_locked` helper functions.      | No locks needed because only one thing runs at a time.                       |
| Blocking code       | Natural: `read_frame()` can simply block waiting for a full frame.               | Must be rewritten as a state machine that handles partial reads.             |
| State isolation     | Each thread has its own locals; shared game state is guarded by the lock.        | All connection state lives in per-socket objects that must be kept manually. |
| Scalability         | Hundreds of connections at most before thread cost matters.                      | Thousands of connections.                                                    |
| Reconnect timer     | `threading.Timer` for the 60 s grace period is simple, with an epoch counter.    | Needs a timer heap integrated into the event loop.                           |
 
**Why threads here.** The game has two active players, one move per turn, and
tiny frames. Scalability is not the limit; correctness is. Blocking reads
with the 4-byte length prefix are simpler to get right than a non-blocking
partial-frame state machine. The cost of threads is the need for a lock, which
I handled with one global `STATE_LOCK`, validate-then-commit updates and an
idempotent `finish_game_locked`, so there are no lock-ordering deadlocks.
 
**What I would change at scale.** If the server had to host many simultaneous
matches, I would move to `selectors` (or `asyncio`) so a thousand idle
connections do not cost a thousand stacks.
 
### B.2 Standard-library choices
 
All modules are in the Python standard library; there are no third-party
dependencies.
 
| Module        | Used for                                                | Why                                                                                         |
| ------------- | ------------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `socket`      | TCP listener, client connection, `SO_REUSEADDR`, `TCP_NODELAY`, `SO_LINGER` | The assignment requires raw sockets; TCP gives ordered, reliable delivery. |
| `struct`      | 4-byte big-endian length prefix (`"!I"`)                | Explicit, portable wire format; defines message boundaries on a byte stream.                |
| `json`        | Message body (UTF-8)                                    | Human-readable in Wireshark, easy to validate, built in.                                    |
| `threading`   | One thread per connection, `Lock`, `Timer`              | Simple concurrency model; `Timer` implements the 60 s reconnect grace period.               |
| `argparse`    | `-i`, `-p`, `-a` options and `--help`                   | Standard CLI parsing with validation and generated help.                                    |
| `sys`         | Exit codes, `stderr`                                    | Clean process exit (130 for Ctrl+C).                                                        |
| `logging`     | Server transition log with timestamps and thread names  | The log is the evidence for the FSM and reconnect requirements.                             |
| `time`        | Timestamps in the message envelope, deadlines           | Needed for the envelope `timestamp` field.                                                  |
| `re`          | Alias validation                                        | One compiled pattern (`ALIAS_RE`) shared by client and server.                              |
| `enum`        | FSM `State` values                                      | Named states instead of strings avoids typos.                                               |
| `typing`      | Type hints                                              | Documentation and editor support; no runtime cost.                                          |
| `unittest`    | 149 tests                                               | Built in; no installs needed on the lab nodes.                                              |
 
**Why not `selectors` / `asyncio` / `http`:** not needed for the chosen
design (see B.1); HTTP would add overhead and hide the custom protocol that the
course wants visible in Wireshark.
 
### B.3 Retrospective
 
**What went right**
 
- A length-prefixed JSON protocol made framing bugs easy to test; the same
  `framing.py` is used by both sides.
- Writing the FSM and protocol documents first (Sprints 1-2) meant Sprint 5
  was an extension (new state `WAITING_RECONNECT`, transitions T16-T20,
  message `STATE_RESUME`) and not a rewrite.
- One lock plus `*_locked` helpers kept the concurrency simple to reason about.
- Automated tests (149) caught regressions while changing the disconnect
  behavior, including a test that proves Ctrl+C sends no DISCONNECT.
- The network lab made the theory visible: the 200 ms iRTT, the retransmissions
  and the RST are all in the capture.
 
**What could be improved**
 
- The first reconnect design used Ctrl+C as an intentional quit, so it
  forfeited instead of pausing. I found this while testing in the lab and fixed
  `client.py` so Ctrl+C is an abrupt drop and `q` is the explicit quit.
- Seat identity is alias plus client IP; add a session token to remove the remaining hijack window.
- Server-side idle/heartbeat detection: a silently dead peer (no RST) is found
  only when a read times out. A periodic ping would find it sooner.
- Only one match at a time. Rooms would allow several games at once and would
  justify a move to `selectors`.
- Lab node settings (IP, routes, resolv.conf) are not persistent; a startup
  script would remove the manual setup.
 
---
 
## Video walkthrough

Video link: [sprint_5_video_walkthrough.mp4](sprint_5_video_walkthrough.mp4)

## Files in this submission

| File                                   | Purpose                                                      |
| -------------------------------------- | ------------------------------------------------------------ |
| `README.md`                            | Entry point: description, setup, flags, layout               |
| `server.py`, `client.py`               | Game server and client                                       |
| `framing.py`, `protocol.py`, `messages.py`, `game_fsm.py`, `cli.py` | Protocol, FSM and CLI helpers   |
| `tests/`                               | 149 unit and end-to-end tests                                |
| `sprint_0_sow.md`                      | Statement of Work                                            |
| `sprint_1_protocol.md`, `sprint_1_fsm.md` | Protocol blueprint and FSM (Sprint 5 addenda added)       |
| `sprint_2_concurrency.md`              | Concurrency design (Sprint 5 addendum added)                 |
| `sprint_4_topology.yaml`               | Exported CML topology                                        |
| `sprint_5_degraded_network.pcap`       | Wireshark capture on the impaired link                       |
| `sprint_5_report.md`                   | This report                                                  |
| `sprint_5_video_walkthrough.mp4`       | Video (link above if not committed)                          |
| `logs/reconnect_log.txt`               | Scripted reconnect demo (client and server logs)             |
