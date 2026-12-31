# Several game clients on one PC

31 December 2026. `-multiple` starts more than one copy of each game, so a map can be tested with real network
clients and no other people. It does not replace playing with people: there is no latency, and scripts aim.

| | R1Delta 5.0.10 | Northstar 1.31.10 | R5Reloaded (SDK v2.3) |
| --- | --- | --- | --- |
| Host | one of the clients, `map <map>` | dedicated server | dedicated server (`r5apex_ds.exe`) |
| Join | `connect 127.0.0.1:27015` | `connect "<LAN address>:37015"` | `connect "<LAN address>:37015"` |
| One account twice | works | server needs `-allowdupeaccounts` and `ns_auth_allow_insecure 1` | patch the running server, below |
| Clients tried | 4 (10.0 GB of video memory at 2560x1080) | 3 (7.9 GB at 1024x576) | 2 |
| Keep apart | `-r1delta_userdir` and `+mcp_start_http` port per client | one profile is enough | one install is enough |

The PC has 10 GB of video memory, which sets the limit.

## What went wrong on the way

- **Northstar and R5Reloaded time out on `127.0.0.1`.** Use the PC's LAN address. Not explained.
- **`hostport` does not move the game port.** Each process takes the first free one from 37015, so start the server first.
  A crashed R5Reloaded server leaves `crashmsg.exe` open, which holds 37015: the next server takes 37016.
- **R5Reloaded drops packets silently when the keys differ.** Clients could join only after `net_useRandomKey 0` was sent
  to the server as well as the clients.
- **R5Reloaded refuses the same account** ("Player's account is already on the server"). For a private test server, change
  one byte in its memory: `r5apex_ds.exe` (sha256 `1185736f571060e0...`) RVA `0x30d25b`, `74` to `EB`. Northstar's switch
  patches the same check. `-noorigin` hangs this build.
- **Northstar divides by zero at 640x360** (`client.dll + 0x79442f`). 1024x576 works.
- **R1Delta:** `mat_setvideomode` during a match leaves the world black. A new control session ends the last one
  (HTTP 404). Wait until every client is in before the next `changelevel`.
- **Northstar server:** set `ns_report_server_to_masterserver 0` in `autoexec_ns_server.cfg`, or the test may be listed publicly.
- **Input without focus.** R1Delta takes `+attack` from its console, and a dead player needs `CC_RespawnPlayer Pilot`.
  R5Reloaded ignores `+attack` over its remote console; window messages work (hold a click 0.12 s, 0.04 s is lost), and
  so does `exec` of a cfg.

## Results

- **R1Delta, our flat Airbase map, 2 against 2:** about three minutes of play stood at 8 to 9: 15 kills credited to players,
  kill cams, assists, called titans fighting. A client left and came back. An earlier match, ended by script, ran the evac
  with the right text for each team and went on to the lobby. All four followed a level change. No script errors.
- **Northstar, dropship intro, 3 players on one team:** each had a seat of their own, saw the others, and landed unhurt.
  - **More players than one ship holds go into the second ship.** `PutPlayerInDropship` fills the four seats of the first
    ship, then the second, so two ships seat a team of eight. Checked with the limit lowered from four seats to two in the
    harness's copy, as this PC cannot run five clients: in 7 of 7 intros two players shared one ship and the third had the
    other, each in a seat of their own (`F:/mrvn-light-ab/multi/nso2`). Only a ninth player would get a random seat.
  - Read the script of the installed Northstar. An old NorthstarMods checkout has a different seat search, which led to a wrong
    note here at first.
- **R5Reloaded, Coliseum, 1 against 1:** opposite spawns, both see each other, leaving and rejoining works. **Found and fixed:**
  the P2020 could not be reloaded, so both players were out of ammo after 14 shots. In `tdm` nothing fills the ammo pool, which
  is what a weapon reloads from; the 60 rounds were only in the backpack. `stage_r5_map.py` now fills both and tops them up.
  In 150 s after that: 55 health drops, 7 deaths, 7 respawns. **Maps staged earlier for `tdm` need staging again.**

Not tried: Titanfall Online and Flowstate.

Evidence: `F:/mrvn-light-ab/multi/` (`r1b`, `nsd3`, `r5h` before and `r5n` after the ammo fix). Scripts:
`.local/respawn/multi/` (`r1hold.py`, `r1play.py`, `nsmulti.py`, `r5play2.py`).
