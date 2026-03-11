# claudesearch

Search and browse your Claude Code conversation history from the terminal.

Find "that thing I asked about last week" instantly. Full-text search across all sessions with regex support, rich output, and session browsing.

Companion to [claudecost](https://github.com/braisrevalderia/claudecost) (cost → content).

## Install

```bash
cd claudesearch
python3 -m venv .venv
source .venv/bin/activate
pip install rich
```

## Usage

```bash
# Search all sessions for a term (supports regex)
python3 claudesearch.py search "ollama models"
python3 claudesearch.py search "def.*parse"

# List all sessions (most recent first)
python3 claudesearch.py list
python3 claudesearch.py list --days 7

# Show messages from a session (use # from list)
python3 claudesearch.py show 1
python3 claudesearch.py show 1 --full     # no truncation

# Sessions grouped by project
python3 claudesearch.py projects

# Overall stats
python3 claudesearch.py stats
```

## Features

- **Full-text search** with regex support and context highlighting
- **Session browser** with message previews
- **Project grouping** — see activity by project
- **Stats dashboard** — message counts, busiest days, date ranges
- Automatically parses `~/.claude/projects/` session files
- Skips subagent sessions and noise (login, meta messages)
- Rich terminal output with colors and tables

## Requirements

- Python 3.11+
- Claude Code (reads `~/.claude/projects/` session data)
