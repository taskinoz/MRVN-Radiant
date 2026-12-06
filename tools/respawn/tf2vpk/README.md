# tf2vpk patch for R1Delta VPKs

`r1delta.patch` applies to [pg9182/tf2vpk](https://github.com/pg9182/tf2vpk) at commit
`b73c54d8e4245075ea207c7e51a2a86fdb94e4ff` (MIT). With it, tf2vpk reads, round-trips
and writes the VPKs that R1Delta repacks Titanfall 1 into.

```
git clone https://github.com/pg9182/tf2vpk && cd tf2vpk
git checkout b73c54d8e4245075ea207c7e51a2a86fdb94e4ff
git apply ../MRVN-Radiant/tools/respawn/tf2vpk/r1delta.patch
go build -o tf2vpk.exe ./cmd/tf2vpk
```

The maintainer's build is `.local/respawn/tf2vpk-r1delta/tf2vpk.exe`.

## How R1Delta's VPKs differ

R1Delta's installer rewrites the Titanfall `vpk/` folder with its own revpk build
(`corvpk.exe`, from [r1delta/revpk-mutated](https://github.com/r1delta/revpk-mutated)). The
game reads the result through `engine/filesystem/r1o_vpk.cpp` in
[r1delta/r1delta](https://github.com/r1delta/r1delta). Measured on the install of
4 December 2026:

| | Retail (TF1, TF2) | R1Delta |
| --- | --- | --- |
| Archive index | the file's `_NNN.vpk` | `0x1337` on every map VPK: the data is in one shared archive, `client_mp_delta_common.bsp.pak000_000.vpk` (12.5 GB), or `server_…` for server VPKs |
| u16 between a file's chunks | the archive index again | `0x0000` |
| Chunk compression | LZHAM | zstd: the 8 bytes `50 41 4D 5F 5F 31 44 52` (u64 `0x5244315F5F4D4150`), then one zstd frame. LZHAM chunks still load |
| Empty files | never | one chunk with both sizes 0 |
| End of tree | NUL | NUL, then one more NUL that the tree size counts |
| `.vvc`/`.vvd` texture flags | TF2: none | often set (TF1 data) |

Everything else (header 2.3, the tree, 1 MiB chunks, CRC32) is retail. Also:

- **The BSPs moved.** Each map's own VPK keeps only its `.ent` files and assets. All 29 BSPs,
  `mp_lobby` included, are in `englishclient_mp_common.bsp.pak000_dir.vpk`. They are
  byte-identical to retail.
- **`mp_rr_canyonlands_64k_x_64k`** (an Apex port) uses archive indices 0–10 in its own
  files, with the same `0x0000` separators and zstd.

## What the patch changes

- `ValvePakIndexR1Delta` (`0x1337`) resolves to the shared archive.
- `ValvePakFile.R1DeltaSeparator` records a `0x0000` separator, so the file serializes
  back to the same bytes.
- `ValvePakDir.TreePadding` does the same for the extra NUL.
- Compressed chunks that start with the marker are decoded with zstd
  (`github.com/klauspost/compress`); `CompressR1DeltaZstd` writes them.
- Chunks with both sizes 0 are accepted; `.vvc`/`.vvd` may carry texture flags.
- **New `pack` command:** `tf2vpk pack [--r1delta] [--zstd] src_dir out_dir client_NAME.bsp.pak000`.
  It writes `english<name>_dir.vpk` and `<name>_000.vpk`. Flags come from `.vpkflags` if it
  exists (`tf2vpk init`), otherwise 0x101. Data always goes to the VPK's own `_000` archive,
  never into R1Delta's shared one.
- `list -t` prints the number of valid files; it used to print the number of failures.

`r1delta_test.go` covers the separator, the zstd marker and the shared archive's name. With
`TF2VPK_R1DELTA_DIR=<folder>` set, it also round-trips every `_dir.vpk` in that folder.

## Checks (6 December 2026)

- **Round trip:** all 320 R1Delta directory VPKs (29 maps × 11 languages, plus the extras)
  and all 38 retail TF2 ones re-serialize byte for byte.
- **Reading:** `list -t` on R1Delta `mp_angel_city` gives 6,145 of 6,145 files with valid
  CRCs.
- **Writing:** `mp_box` unpacked, then repacked with `pack --r1delta --zstd`, gives 238 of
  238 valid files with identical contents, and a directory file of the original's size
  (16,691 bytes).
- **In R1Delta:** `mp_box`'s files and BSP, renamed to `mp_mrvnbox`, were packed with
  `pack --r1delta --zstd`. The two files went into `D:/Games/Titanfall/vpk/` and were
  removed afterwards. R1Delta (`%LOCALAPPDATA%/R1Delta/current`) loaded `mp_mrvnbox`
  through the ARES R1 harness. It reported that map as current, spawned the player, and
  traces hit the floor (`finished: true`). No other VPK holds that BSP, so it came from the
  packed one.
