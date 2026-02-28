# SITREP

```
 ███████╗██╗████████╗██████╗ ███████╗██████╗
 ██╔════╝██║╚══██╔══╝██╔══██╗██╔════╝██╔══██╗
 ███████╗██║   ██║   ██████╔╝█████╗  ██████╔╝
 ╚════██║██║   ██║   ██╔══██╗██╔══╝  ██╔═══╝
 ███████║██║   ██║   ██║  ██║███████╗██║
 ╚══════╝╚═╝   ╚═╝   ╚═╝  ╚═╝╚══════╝╚═╝
```

A zero-input project command center for your terminal. Sitrep auto-reads GSD `.planning` docs, scans git repos, and pulls GitHub data — so your dashboard stays current without you touching it.

## Features

- **Auto-reads GSD `.planning` directories** — parses `STATE.md`, `ROADMAP.md`, `PROJECT.md`, and `MILESTONES.md` live
- **Git-aware** — shows branch, last commit, dirty file count, and activity pulse
- **GitHub integration** — import repos directly from GitHub
- **Priority & tagging** — the only manual fields you ever set
- **Rich terminal UI** — progress bars, status icons, color-coded pulse indicators
- **SQLite-backed** — lightweight, portable, no server needed
- **Export to JSON** — dump everything for scripts or backups

## Install

### Quick Install (Linux / macOS / WSL)

```bash
git clone https://github.com/abreudataworks/Sitrep.git
cd Sitrep
bash setup.sh
```

This installs dependencies, copies `sitrep` to `~/.local/bin`, and adds it to your PATH.

### Manual Install

```bash
pip install rich click requests
python sitrep.py
```

Or with the requirements file:

```bash
pip install -r requirements.txt
python sitrep.py
```

## Usage

### Dashboard

```bash
sitrep                        # Full dashboard with all projects
sitrep dashboard -c           # Compact mode (hides progress bars)
sitrep dashboard -f active    # Filter by status
sitrep dashboard -s pulse     # Sort by: priority, progress, pulse, name
```

### Scan for Projects

```bash
sitrep scan ~/projects        # Discover git repos (default depth: 2)
sitrep scan /code --depth 3   # Deeper scan
```

Sitrep finds git repos, detects GSD `.planning` folders, and offers to import each one.

### Detailed Project View

```bash
sitrep show insider-signal    # Full detail panel
sitrep show dade              # Fuzzy name matching works
```

### Import from GitHub

```bash
sitrep github abreudataworks/miami21-translator
```

### Set Priority & Tags

```bash
sitrep set insider-signal -p high
sitrep set ground-truth -t "climate,gis,miami"
```

### Export

```bash
sitrep export                 # Writes timestamped JSON file
```

### Config

```bash
sitrep config                         # Show current config
sitrep config --github-token ghp_...  # Set GitHub token for higher API limits
```

## How It Works

Sitrep reads project state from three sources, in priority order:

1. **GSD `.planning` docs** — `STATE.md` for status/focus, `ROADMAP.md` for progress, `PROJECT.md` for description/stack, `MILESTONES.md` for shipped history
2. **Git metadata** — branch, last commit, uncommitted changes, activity pulse (HOT/WARM/COOL/COLD/DEAD)
3. **SQLite database** — stores project paths, GitHub URLs, and the two manual fields (priority, tags)

You never manually update status or progress. Sitrep reads it live from your existing project files.

## Pulse Indicators

| Icon | Label | Meaning |
|------|-------|---------|
| 🔥 | HOT | Commit within 2 days |
| 🟢 | WARM | Commit within 7 days |
| 🟡 | COOL | Commit within 14 days |
| 🔴 | COLD | Commit within 30 days |
| ⚫ | DEAD | No commits in 30+ days |

## Data Storage

- **Database:** `~/.sitrep/sitrep.db`
- **Config:** `~/.sitrep/config.json`

## Dependencies

- Python 3.8+
- [rich](https://github.com/Textualize/rich) — terminal UI
- [click](https://github.com/pallets/click) — CLI framework
- [requests](https://github.com/psf/requests) — GitHub API
- `git` — for repo scanning (optional but recommended)

## License

[MIT](LICENSE)
