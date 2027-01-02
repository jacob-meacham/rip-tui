# rip

A 4K Blu-ray ripping utility for Emby media servers.

Rips discs via `makemkvcon`, organizes output into Emby-compatible folder structures, and supports movies, multi-disc movies, and TV shows. Includes TMDb integration for metadata lookup and fuzzy title matching.

Running `rip` with no arguments launches an interactive inline CLI that scans the disc, shows a menu, and walks you through the rip with inline progress.

## Prerequisites

- [MakeMKV](https://www.makemkv.com/) installed with `makemkvcon` on your `PATH`
- `mkvmerge` to join multi-disc movies (`apt install mkvtoolnix`). Without it the
  parts are kept separate.
- [uv](https://docs.astral.sh/uv/) package manager
- Python 3.11+
- A Blu-ray/UHD drive

## Install

Install `rip` globally so it's available on your `PATH`:

```sh
uv tool install -e /path/to/rip-tui
```

Or from the repo directory:

```sh
uv tool install -e .
```

This puts a `rip` command in `~/.local/bin/` (make sure that's on your `PATH`).

To update after pulling changes:

```sh
uv tool install --force -e .
```

## Usage

### Interactive mode

Launch the interactive CLI by running `rip` with no arguments:

```sh
rip
```

### CLI commands

```sh
# Rip a single-disc movie (all titles + extras)
rip movie "Dune (2021)"

# Rip main feature only, skip extras
rip movie "Dune (2021)" --no-extras

# Rip a multi-disc movie (prompts for disc swaps)
rip multi "Lawrence of Arabia (1962)" --discs 2

# Rip a TV show disc. Episodes continue from those already in the library;
# use --first-episode to override.
rip tv "Seinfeld" 3
rip tv "Seinfeld" 3 --first-episode 9

# Rip a stack of discs, backing up each while the last one is remuxed
rip batch

# Rip from an existing backup, without the disc
rip movie "Dune (2021)" --backup /mnt/media/Rips-Staging/.pipeline-backup/.backup

# Re-organize any completed leftovers in Rips-Staging
rip organize

# Show disc title info without ripping
rip info

# Eject the disc
rip eject
```

Nothing in the library is ever overwritten: if the movie or an episode is already
there, the rip stops before the long part and says so.

Run `rip --help` or `rip <command> --help` for full option details.

## Configuration

Config is loaded from (in priority order):

1. Environment variables prefixed with `RIPPER_` (e.g. `RIPPER_TMDB_API_KEY`)
2. TOML file at `~/.config/ripper/config.toml`

Copy the example config to get started:

```sh
mkdir -p ~/.config/ripper
cp config/ripper.example.toml ~/.config/ripper/config.toml
```

### Settings

| Setting | Env var | Default | Description |
|---|---|---|---|
| `tmdb_api_key` | `RIPPER_TMDB_API_KEY` | `""` | TMDb API key for metadata lookup |
| `discdb_enabled` | `RIPPER_DISCDB_ENABLED` | `true` | Identify discs and name extras with TheDiscDB |
| `auto_lookup` | `RIPPER_AUTO_LOOKUP` | `true` | Auto-search TMDb for titles |
| `fuzzy_threshold` | `RIPPER_FUZZY_THRESHOLD` | `75` | Fuzzy match score threshold (0-100) |
| `staging_dir` | `RIPPER_STAGING_DIR` | `/mnt/media/Rips-Staging` | Temp directory for ripped files |
| `movies_dir` | `RIPPER_MOVIES_DIR` | `/mnt/media/Movies` | Emby movies library path |
| `tv_dir` | `RIPPER_TV_DIR` | `/mnt/media/TV` | Emby TV library path |
| `device` | `RIPPER_DEVICE` | `/dev/sr0` | Optical drive device path |
| `auto_eject` | `RIPPER_AUTO_EJECT` | `true` | Eject disc after ripping |
| `min_main_length` | `RIPPER_MIN_MAIN_LENGTH` | `3600` | Seconds threshold for main feature |
| `min_extra_length` | `RIPPER_MIN_EXTRA_LENGTH` | `30` | Skip titles shorter than this |
| `notify_terminal` | `RIPPER_NOTIFY_TERMINAL` | `true` | Ring the terminal bell when input is needed |
| `notify_slack_webhook_url` | `RIPPER_NOTIFY_SLACK_WEBHOOK_URL` | `""` | Slack incoming webhook |
| `emby_url` | `RIPPER_EMBY_URL` | `""` | Emby server to ask for a library scan after each rip |
| `emby_api_key` | `RIPPER_EMBY_API_KEY` | `""` | Emby API key (must be allowed to start a scan) |

In the TOML file settings live in sections; see `config/ripper.example.toml`.

## Running next to Emby

Keep `staging_dir`, `movies_dir` and `tv_dir` on one filesystem. Organizing a rip
is then an instant rename, and Emby never sees a partial file.

If Emby runs on another machine and reads the library over SMB or NFS, it gets no
change events for new files. Set `emby_url` and `emby_api_key` to have new rips
show up straight away rather than at the next scheduled scan.

## Development

### Setup

```sh
git clone <repo-url>
cd rip-tui
uv sync --dev
```

### Run from source

```sh
uv run rip
```

### Tests

```sh
uv run pytest
```

### Progress debug harness

Capture a detailed JSONL trace of MakeMKV progress parsing:

```sh
RIPPER_PROGRESS_DEBUG=1 rip
```

Or write to a specific path:

```sh
RIPPER_PROGRESS_DEBUG=1 RIPPER_PROGRESS_DEBUG_FILE=/tmp/rip-progress.jsonl rip movie "Dune (2021)"
```

Summarize the trace after the run:

```sh
rip debug-progress /tmp/rip-progress.jsonl --tail 25 --show-raw
```

### Lint and format

```sh
uv run ruff check .
uv run ruff format .
```

### Type check

```sh
uv run pyright
```

## Project structure

```
src/ripper/
  cli.py                 # Typer CLI entry point
  config/settings.py     # Pydantic settings (env + TOML)
  core/
    makemkv.py           # makemkvcon commands and robot output format
    scanner.py           # List the titles on a disc or backup
    ripper.py            # Run backups and remuxes, with cancellation
    progress.py          # Progress parsing
    progress_debug.py    # Optional progress trace
    disc.py              # Disc data models
    episodes.py          # Which titles are which episodes
    library.py           # What is already in the Emby library
    organizer.py         # Move files into Emby folder structure
  metadata/
    lookup.py            # Synchronous entry points for the clients below
    discdb.py, tmdb.py   # API clients
    classifier.py        # Title classification (main vs extras)
    matcher.py           # Disc name cleaning and fuzzy matching
  integrations/emby.py   # Library scan
  notifications/         # Terminal bell and Slack
  tui/
    app.py               # Interactive mode
    batch.py             # Batch mode
    prepare.py           # Back up, index and identify a disc
    jobs.py              # Plan a rip
    flows.py             # Carry out a planned rip
    prompts.py           # Menus and questions
    display.py           # Progress bars and tables
```

Interactive, batch and CLI rips all go through `prepare.py`, `jobs.py` and
`flows.py`. Title IDs must always come from scanning the backup with the same
`--minlength` used to rip it, because makemkvcon numbers titles after filtering.
