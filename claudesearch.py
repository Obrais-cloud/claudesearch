#!/usr/bin/env python3
"""claudesearch — Search and browse your Claude Code conversation history.

Full-text search across all Claude Code sessions. Find that thing you
discussed last week, browse conversations by project, and preview messages.
"""

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

try:
    from rich.console import Console
    from rich.table import Table
    from rich.panel import Panel
    from rich.text import Text
    from rich.columns import Columns
    from rich.markup import escape
    from rich import box
    from rich.syntax import Syntax
    from rich.highlighter import RegexHighlighter
except ImportError:
    print("Error: 'rich' package required. Install with: pip install rich")
    sys.exit(1)

console = Console()

CLAUDE_DIR = Path.home() / ".claude" / "projects"


def parse_session(filepath: Path) -> dict:
    """Parse a session JSONL file into structured data."""
    messages = []
    session_id = None
    project = None
    cwd = None
    first_ts = None
    last_ts = None
    version = None

    try:
        with open(filepath, "r") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue

                entry_type = entry.get("type", "")

                # Skip non-message entries
                if entry_type in ("file-history-snapshot", "progress", "summary"):
                    continue

                if not session_id and entry.get("sessionId"):
                    session_id = entry["sessionId"]
                if not project and entry.get("cwd"):
                    cwd = entry["cwd"]
                if not version and entry.get("version"):
                    version = entry["version"]

                ts_str = entry.get("timestamp")
                if ts_str:
                    try:
                        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                        if not first_ts or ts < first_ts:
                            first_ts = ts
                        if not last_ts or ts > last_ts:
                            last_ts = ts
                    except (ValueError, TypeError):
                        ts = None
                else:
                    ts = None

                msg = entry.get("message", {})
                if not msg:
                    continue

                role = msg.get("role", "")
                if not role:
                    continue

                # Skip meta messages
                if entry.get("isMeta"):
                    continue

                content = msg.get("content", "")
                text = extract_text(content)

                if text and not is_noise(text):
                    messages.append({
                        "role": role,
                        "text": text,
                        "timestamp": ts,
                    })
    except (OSError, UnicodeDecodeError):
        return None

    if not messages:
        return None

    # Derive project name from directory
    proj_dir = filepath.parent.name
    if proj_dir == "-":
        project_name = "~ (home)"
    else:
        # Convert encoded path back: -Users-braisrevalderia-foo-bar -> ~/foo/bar
        project_name = proj_dir
        home_prefix = f"-Users-{Path.home().name}-"
        if project_name.startswith(home_prefix):
            remainder = project_name[len(home_prefix):]
            project_name = "~/" + remainder.replace("-", "/") if remainder else "~"
        elif project_name == f"-Users-{Path.home().name}":
            project_name = "~"
        else:
            project_name = project_name.replace("-", "/")

    return {
        "session_id": session_id or filepath.stem,
        "file": filepath,
        "project": project_name,
        "cwd": cwd,
        "version": version,
        "messages": messages,
        "first_ts": first_ts,
        "last_ts": last_ts,
        "msg_count": len(messages),
        "first_user_msg": next((m["text"] for m in messages if m["role"] == "user"), ""),
    }


def extract_text(content) -> str:
    """Extract plain text from message content (string or list of blocks)."""
    if isinstance(content, str):
        # Strip XML-like tags for cleaner search
        text = re.sub(r"<[^>]+>", " ", content)
        return text.strip()
    elif isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif block.get("type") == "thinking":
                    # Include thinking for search but mark it
                    parts.append(block.get("thinking", ""))
                elif block.get("type") == "tool_use":
                    inp = block.get("input", {})
                    if isinstance(inp, dict):
                        for v in inp.values():
                            if isinstance(v, str):
                                parts.append(v)
                elif block.get("type") == "tool_result":
                    rc = block.get("content", "")
                    if isinstance(rc, str):
                        parts.append(rc)
            elif isinstance(block, str):
                parts.append(block)
        return " ".join(parts).strip()
    return ""


def is_noise(text: str) -> bool:
    """Filter out noisy/meta messages."""
    noise_patterns = [
        r"^<local-command-caveat>",
        r"^<local-command-stdout>",
        r"^Login successful$",
        r"^<command-name>/login",
    ]
    for pat in noise_patterns:
        if re.match(pat, text.strip()):
            return True
    return False


def load_all_sessions(days: int = 0) -> list:
    """Load all session files."""
    if not CLAUDE_DIR.exists():
        console.print("[red]Claude projects directory not found[/red]")
        sys.exit(1)

    sessions = []
    cutoff = None
    if days > 0:
        cutoff = datetime.now().astimezone() - timedelta(days=days)

    for project_dir in CLAUDE_DIR.iterdir():
        if not project_dir.is_dir():
            continue
        for jsonl_file in project_dir.glob("*.jsonl"):
            # Skip subagent files
            if "subagents" in str(jsonl_file):
                continue
            session = parse_session(jsonl_file)
            if session:
                if cutoff and session["last_ts"]:
                    if session["last_ts"] < cutoff:
                        continue
                sessions.append(session)

    sessions.sort(key=lambda s: s["last_ts"] or datetime.min.replace(tzinfo=None), reverse=True)
    return sessions


def cmd_list(args):
    """List all sessions."""
    sessions = load_all_sessions(args.days)

    if not sessions:
        console.print("[yellow]No sessions found[/yellow]")
        return

    table = Table(
        title="Claude Code Sessions",
        box=box.ROUNDED,
        show_lines=False,
        title_style="bold cyan",
    )
    table.add_column("#", style="dim", width=4)
    table.add_column("Date", style="green", width=12)
    table.add_column("Project", style="cyan", width=30)
    table.add_column("Messages", justify="right", style="yellow", width=8)
    table.add_column("First Message", style="white", max_width=60)

    limit = args.top or len(sessions)
    for i, s in enumerate(sessions[:limit], 1):
        date_str = s["last_ts"].strftime("%Y-%m-%d") if s["last_ts"] else "unknown"
        first_msg = s["first_user_msg"][:80].replace("\n", " ")
        table.add_row(
            str(i),
            date_str,
            s["project"],
            str(s["msg_count"]),
            first_msg,
        )

    console.print(table)
    console.print(f"\n[dim]{len(sessions)} total sessions[/dim]")


def cmd_search(args):
    """Full-text search across all sessions."""
    query = args.query
    sessions = load_all_sessions(args.days)

    if not sessions:
        console.print("[yellow]No sessions found[/yellow]")
        return

    try:
        pattern = re.compile(query, re.IGNORECASE)
    except re.error:
        # Fall back to literal search
        pattern = re.compile(re.escape(query), re.IGNORECASE)

    results = []
    for session in sessions:
        matches = []
        for msg in session["messages"]:
            if pattern.search(msg["text"]):
                matches.append(msg)
        if matches:
            results.append((session, matches))

    if not results:
        console.print(f"[yellow]No results for '{query}'[/yellow]")
        return

    total_matches = sum(len(m) for _, m in results)
    console.print(
        f"\n[bold green]Found {total_matches} matches across {len(results)} sessions[/bold green]\n"
    )

    limit = args.top or 10
    for session, matches in results[:limit]:
        date_str = session["last_ts"].strftime("%Y-%m-%d %H:%M") if session["last_ts"] else "unknown"
        header = f"[cyan]{session['project']}[/cyan] · [dim]{date_str}[/dim] · [yellow]{len(matches)} matches[/yellow]"
        console.print(header)

        shown = 0
        for msg in matches:
            if shown >= 3:
                remaining = len(matches) - shown
                console.print(f"  [dim]... and {remaining} more matches[/dim]")
                break

            role_color = "blue" if msg["role"] == "user" else "green"
            role_label = "You" if msg["role"] == "user" else "Claude"

            # Extract context around match
            text = msg["text"]
            match = pattern.search(text)
            if match:
                start = max(0, match.start() - 80)
                end = min(len(text), match.end() + 80)
                snippet = text[start:end].replace("\n", " ")
                if start > 0:
                    snippet = "..." + snippet
                if end < len(text):
                    snippet = snippet + "..."

                # Highlight the match
                highlighted = pattern.sub(
                    lambda m: f"[bold red]{escape(m.group())}[/bold red]",
                    escape(snippet),
                )
                console.print(f"  [{role_color}]{role_label}[/{role_color}]: {highlighted}")
            shown += 1

        console.print()

    if len(results) > limit:
        console.print(f"[dim]Showing {limit} of {len(results)} sessions. Use --top to see more.[/dim]")


def cmd_show(args):
    """Show messages from a specific session."""
    sessions = load_all_sessions(args.days)

    if not sessions:
        console.print("[yellow]No sessions found[/yellow]")
        return

    # Accept session number (1-indexed from list) or session ID
    target = args.session
    session = None

    if target.isdigit():
        idx = int(target) - 1
        if 0 <= idx < len(sessions):
            session = sessions[idx]
    else:
        for s in sessions:
            if s["session_id"].startswith(target):
                session = s
                break

    if not session:
        console.print(f"[red]Session '{target}' not found[/red]")
        return

    date_str = session["last_ts"].strftime("%Y-%m-%d %H:%M") if session["last_ts"] else "unknown"
    console.print(
        Panel(
            f"[cyan]Project:[/cyan] {session['project']}\n"
            f"[cyan]Date:[/cyan] {date_str}\n"
            f"[cyan]Messages:[/cyan] {session['msg_count']}\n"
            f"[cyan]Version:[/cyan] {session['version'] or 'unknown'}\n"
            f"[cyan]Session:[/cyan] [dim]{session['session_id']}[/dim]",
            title="[bold cyan]Session Info[/bold cyan]",
            box=box.ROUNDED,
        )
    )
    console.print()

    limit = args.top or 50
    shown = 0
    for msg in session["messages"]:
        if shown >= limit:
            remaining = session["msg_count"] - shown
            console.print(f"\n[dim]... {remaining} more messages. Use --top to see more.[/dim]")
            break

        role_color = "blue" if msg["role"] == "user" else "green"
        role_label = "You" if msg["role"] == "user" else "Claude"
        ts = ""
        if msg["timestamp"]:
            ts = f" [dim]{msg['timestamp'].strftime('%H:%M:%S')}[/dim]"

        text = msg["text"]
        # Truncate very long messages
        if len(text) > 500 and not args.full:
            text = text[:500] + "\n... [dim](truncated, use --full to see all)[/dim]"

        text = text.replace("\n", "\n  ")
        console.print(f"[{role_color}]{role_label}[/{role_color}]{ts}: {escape(text)}")
        console.print()
        shown += 1


def cmd_projects(args):
    """Show sessions grouped by project."""
    sessions = load_all_sessions(args.days)

    if not sessions:
        console.print("[yellow]No sessions found[/yellow]")
        return

    by_project = defaultdict(list)
    for s in sessions:
        by_project[s["project"]].append(s)

    table = Table(
        title="Sessions by Project",
        box=box.ROUNDED,
        title_style="bold cyan",
    )
    table.add_column("Project", style="cyan", width=40)
    table.add_column("Sessions", justify="right", style="yellow", width=10)
    table.add_column("Messages", justify="right", style="green", width=10)
    table.add_column("Last Active", style="white", width=12)

    rows = []
    for proj, sess_list in by_project.items():
        total_msgs = sum(s["msg_count"] for s in sess_list)
        last_active = max(
            (s["last_ts"] for s in sess_list if s["last_ts"]),
            default=None,
        )
        last_str = last_active.strftime("%Y-%m-%d") if last_active else "unknown"
        rows.append((proj, len(sess_list), total_msgs, last_str, last_active))

    rows.sort(key=lambda r: r[4] or datetime.min.replace(tzinfo=None), reverse=True)
    for proj, count, msgs, last_str, _ in rows:
        table.add_row(proj, str(count), str(msgs), last_str)

    console.print(table)


def cmd_stats(args):
    """Show overall stats."""
    sessions = load_all_sessions(args.days)

    if not sessions:
        console.print("[yellow]No sessions found[/yellow]")
        return

    total_sessions = len(sessions)
    total_messages = sum(s["msg_count"] for s in sessions)
    total_user = sum(
        sum(1 for m in s["messages"] if m["role"] == "user") for s in sessions
    )
    total_assistant = sum(
        sum(1 for m in s["messages"] if m["role"] == "assistant") for s in sessions
    )
    projects = len(set(s["project"] for s in sessions))

    # Messages per day
    by_day = defaultdict(int)
    for s in sessions:
        for m in s["messages"]:
            if m["timestamp"]:
                day = m["timestamp"].strftime("%Y-%m-%d")
                by_day[day] += 1

    if by_day:
        busiest_day = max(by_day, key=by_day.get)
        busiest_count = by_day[busiest_day]
    else:
        busiest_day = "N/A"
        busiest_count = 0

    # Average messages per session
    avg_msgs = total_messages / total_sessions if total_sessions else 0

    # Date range
    dates = [s["last_ts"] for s in sessions if s["last_ts"]]
    earliest = min(dates).strftime("%Y-%m-%d") if dates else "N/A"
    latest = max(dates).strftime("%Y-%m-%d") if dates else "N/A"

    panel_text = (
        f"[cyan]Sessions:[/cyan]         {total_sessions}\n"
        f"[cyan]Projects:[/cyan]         {projects}\n"
        f"[cyan]Total messages:[/cyan]   {total_messages:,}\n"
        f"[cyan]  You:[/cyan]            {total_user:,}\n"
        f"[cyan]  Claude:[/cyan]         {total_assistant:,}\n"
        f"[cyan]Avg msgs/session:[/cyan] {avg_msgs:.0f}\n"
        f"[cyan]Date range:[/cyan]       {earliest} → {latest}\n"
        f"[cyan]Busiest day:[/cyan]      {busiest_day} ({busiest_count:,} msgs)"
    )

    console.print(Panel(panel_text, title="[bold cyan]Claude Code Stats[/bold cyan]", box=box.ROUNDED))


def main():
    parser = argparse.ArgumentParser(
        description="Search and browse Claude Code conversation history",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""Examples:
  claudesearch search "ollama models"     Search all sessions for "ollama models"
  claudesearch list                       List all sessions
  claudesearch list --days 7              Sessions from the last 7 days
  claudesearch show 1                     Show messages from session #1
  claudesearch show 1 --full              Show full messages (no truncation)
  claudesearch projects                   Sessions grouped by project
  claudesearch stats                      Overall usage stats
""",
    )
    parser.add_argument("--days", type=int, default=0, help="Limit to last N days")

    subparsers = parser.add_subparsers(dest="command")

    # search
    p_search = subparsers.add_parser("search", help="Full-text search across sessions")
    p_search.add_argument("query", help="Search query (supports regex)")
    p_search.add_argument("--top", type=int, default=10, help="Max sessions to show")

    # list
    p_list = subparsers.add_parser("list", help="List all sessions")
    p_list.add_argument("--top", type=int, default=0, help="Max sessions to show")

    # show
    p_show = subparsers.add_parser("show", help="Show messages from a session")
    p_show.add_argument("session", help="Session number (from list) or session ID prefix")
    p_show.add_argument("--top", type=int, default=50, help="Max messages to show")
    p_show.add_argument("--full", action="store_true", help="Show full messages (no truncation)")

    # projects
    p_projects = subparsers.add_parser("projects", help="Sessions grouped by project")

    # stats
    p_stats = subparsers.add_parser("stats", help="Overall usage statistics")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    commands = {
        "search": cmd_search,
        "list": cmd_list,
        "show": cmd_show,
        "projects": cmd_projects,
        "stats": cmd_stats,
    }

    commands[args.command](args)


if __name__ == "__main__":
    main()
