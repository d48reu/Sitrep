#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════╗
║  SITREP — Project Command Center                           ║
║  A zero-input project tracker that reads GSD .planning docs ║
╚══════════════════════════════════════════════════════════════╝

Usage:
    sitrep                      → Dashboard (auto-reads all project data)
    sitrep show <name>          → Detailed project view
    sitrep scan <path>          → Discover git repos + .planning folders
    sitrep github <owner/repo>  → Import from GitHub
    sitrep set <name>           → Set priority/tags (only manual fields)
    sitrep export               → Export all data as JSON
    sitrep config               → Show/set config

Requires: pip install rich click requests
"""

import sqlite3
import os
import re
import json
import subprocess
from datetime import datetime, timezone, timedelta
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.text import Text
from rich import box

# ─── Config ──────────────────────────────────────────────────────────
APP_DIR = Path.home() / ".sitrep"
DB_PATH = APP_DIR / "sitrep.db"
CONFIG_PATH = APP_DIR / "config.json"

PRIORITIES = ["critical", "high", "medium", "low"]

STATUS_COLORS = {
    "active": "green",
    "paused": "yellow",
    "planning": "cyan",
    "shipped": "blue",
    "archived": "dim",
    "unknown": "dim",
}
STATUS_ICONS = {
    "active": "●",
    "paused": "◐",
    "planning": "○",
    "shipped": "✔",
    "archived": "▪",
    "unknown": "?",
}
PRIORITY_COLORS = {
    "critical": "bold red",
    "high": "yellow",
    "medium": "white",
    "low": "dim",
}
PRIORITY_ICONS = {
    "critical": "▲▲",
    "high": "▲ ",
    "medium": "── ",
    "low": "▽ ",
}

PULSE_THRESHOLDS = [
    (2, "🔥", "HOT", "bold red"),
    (7, "🟢", "WARM", "green"),
    (14, "🟡", "COOL", "yellow"),
    (30, "🔴", "COLD", "red"),
    (999999, "⚫", "DEAD", "dim"),
]

console = Console()

BANNER = """[bold blue]
 ███████╗██╗████████╗██████╗ ███████╗██████╗
 ██╔════╝██║╚══██╔══╝██╔══██╗██╔════╝██╔══██╗
 ███████╗██║   ██║   ██████╔╝█████╗  ██████╔╝
 ╚════██║██║   ██║   ██╔══██╗██╔══╝  ██╔═══╝
 ███████║██║   ██║   ██║  ██║███████╗██║
 ╚══════╝╚═╝   ╚═╝   ╚═╝  ╚═╝╚══════╝╚═╝
[/bold blue]"""

DIVIDER = "[dim blue]" + "═" * 68 + "[/dim blue]"
THIN_DIV = "[dim blue]" + "─" * 68 + "[/dim blue]"


# ─── Database ────────────────────────────────────────────────────────
def init_db():
    APP_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            local_path TEXT DEFAULT '',
            github_repo TEXT DEFAULT '',
            github_url TEXT DEFAULT '',
            priority TEXT DEFAULT 'medium',
            tags TEXT DEFAULT '',
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    return conn


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def now_iso():
    return datetime.now(timezone.utc).isoformat()


# ─── GSD .planning Parsers ───────────────────────────────────────────

def has_planning(local_path):
    if not local_path:
        return False
    return (Path(local_path) / ".planning").is_dir()


def read_file_safe(filepath):
    try:
        return Path(filepath).read_text(encoding="utf-8")
    except Exception:
        return ""


def parse_state_md(local_path):
    content = read_file_safe(Path(local_path) / ".planning" / "STATE.md")
    if not content:
        return {}

    result = {}

    # Status line
    status_match = re.search(r'^Status:\s*(.+)$', content, re.MULTILINE)
    if status_match:
        status_text = status_match.group(1).lower()
        if "shipped" in status_text:
            result["status"] = "shipped"
        elif "paused" in status_text or "hold" in status_text:
            result["status"] = "paused"
        elif "planning" in status_text:
            result["status"] = "planning"
        elif "active" in status_text or "in progress" in status_text or "executing" in status_text:
            result["status"] = "active"
        elif "archived" in status_text:
            result["status"] = "archived"
        result["status_text"] = status_match.group(1).strip()

    # Current focus
    focus_match = re.search(r'\*\*Current focus:\*\*\s*(.+)', content)
    if focus_match:
        result["focus"] = focus_match.group(1).strip()

    # Last activity
    activity_match = re.search(r'Last activity:\s*(.+?)(?:\s*--|\s*$)', content, re.MULTILINE)
    if activity_match:
        result["last_activity"] = activity_match.group(1).strip()

    # Phase
    phase_match = re.search(r'^Phase:\s*(.+)$', content, re.MULTILINE)
    if phase_match:
        result["phase"] = phase_match.group(1).strip()

    # Stopped at
    stopped_match = re.search(r'Stopped at:\s*(.+?)$', content, re.MULTILINE)
    if stopped_match:
        stopped = stopped_match.group(1).strip()
        if stopped.lower() not in ("none", "n/a", ""):
            result["stopped_at"] = stopped

    return result


def parse_roadmap_md(local_path):
    content = read_file_safe(Path(local_path) / ".planning" / "ROADMAP.md")
    if not content:
        return {}

    result = {}

    # Count milestones (top level ✅ vs non-✅)
    milestones_done = len(re.findall(r'^- ✅', content, re.MULTILINE))

    # Count phase checkboxes [x] vs [ ]
    phases_done = len(re.findall(r'- \[x\]', content, re.IGNORECASE))
    phases_total = phases_done + len(re.findall(r'- \[ \]', content))

    if phases_total > 0:
        result["phases_done"] = phases_done
        result["phases_total"] = phases_total
        result["progress"] = round((phases_done / phases_total) * 100)
    elif milestones_done > 0:
        # All milestones shipped, no open checkboxes
        result["phases_done"] = milestones_done
        result["phases_total"] = milestones_done
        result["progress"] = 100
    else:
        result["progress"] = 0
        result["phases_done"] = 0
        result["phases_total"] = 0

    # Extract milestone names
    milestone_lines = re.findall(r'^- (?:✅|⬜|🔲)\s*\*\*(.+?)\*\*', content, re.MULTILINE)
    result["milestones"] = milestone_lines

    return result


def parse_project_md(local_path):
    content = read_file_safe(Path(local_path) / ".planning" / "PROJECT.md")
    if not content:
        return {}

    result = {}

    # Title
    title_match = re.search(r'^# (.+)$', content, re.MULTILINE)
    if title_match:
        result["title"] = title_match.group(1).strip()

    # What This Is — first paragraph
    what_match = re.search(
        r'## What This Is\s*\n\s*(.+?)(?=\n\n##|\n##|\Z)',
        content, re.DOTALL
    )
    if what_match:
        desc = what_match.group(1).strip()
        first_sentence = re.split(r'(?<=[.!?])\s', desc)
        if first_sentence:
            result["description"] = first_sentence[0][:200]

    # Core Value
    core_match = re.search(r'\*\*Core value:\*\*\s*(.+)', content)
    if not core_match:
        core_match = re.search(r'## Core Value\s*\n\s*(.+)', content)
    if core_match:
        result["core_value"] = core_match.group(1).strip()

    # Tech stack
    stack_match = re.search(r'\*\*Tech stack:\*\*\s*(.+?)(?:\n\n|\Z)', content, re.DOTALL)
    if stack_match:
        result["tech_stack"] = stack_match.group(1).strip().replace("\n", " ")

    # Lines of code
    loc_match = re.search(r'(\d[\d,]+)\s*LOC', content)
    if loc_match:
        result["loc"] = loc_match.group(1).replace(",", "")

    # Requirements
    validated = len(re.findall(r'^- ✓', content, re.MULTILINE))
    active_reqs = len(re.findall(r'^- ○|^- ◻', content, re.MULTILINE))
    if validated > 0:
        result["requirements_done"] = validated
        result["requirements_active"] = active_reqs

    return result


def parse_milestones_md(local_path):
    content = read_file_safe(Path(local_path) / ".planning" / "MILESTONES.md")
    if not content:
        return {}

    result = {"shipped_milestones": []}

    sections = re.split(r'^## ', content, flags=re.MULTILINE)
    for section in sections[1:]:
        lines = section.strip().split("\n")
        name = lines[0].strip()

        ms = {"name": name}

        shipped_match = re.search(r'Shipped:\s*([\d-]+)', section)
        if shipped_match:
            ms["shipped_date"] = shipped_match.group(1)

        delivered_match = re.search(r'\*\*Delivered:\*\*\s*(.+?)(?:\n\n|\Z)', section, re.DOTALL)
        if delivered_match:
            ms["summary"] = delivered_match.group(1).strip()[:200]

        loc_match = re.search(r'Lines of code:\s*([\d,]+)', section)
        if loc_match:
            ms["loc"] = loc_match.group(1)

        phases_match = re.search(r'Phases:\s*(.+?)(?:\n|$)', section)
        if phases_match:
            ms["phases"] = phases_match.group(1).strip()

        result["shipped_milestones"].append(ms)

    return result


# ─── Git Helpers ─────────────────────────────────────────────────────

def git_info(repo_path):
    info = {}
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "log", "-1", "--format=%H|%s|%ai"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0 and result.stdout.strip():
            parts = result.stdout.strip().split("|", 2)
            info["last_commit_hash"] = parts[0][:8]
            info["last_commit_msg"] = parts[1] if len(parts) > 1 else ""
            info["last_commit_date"] = parts[2] if len(parts) > 2 else ""

        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            info["branch"] = result.stdout.strip()

        result = subprocess.run(
            ["git", "-C", str(repo_path), "status", "--porcelain"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            changes = result.stdout.strip().split("\n") if result.stdout.strip() else []
            info["dirty"] = len(changes)

        result = subprocess.run(
            ["git", "-C", str(repo_path), "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            info["remote"] = result.stdout.strip()

    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    return info


def git_pulse(repo_path):
    try:
        result = subprocess.run(
            ["git", "-C", str(repo_path), "log", "-1", "--format=%ai"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode != 0 or not result.stdout.strip():
            return "⚫", "DEAD", "dim", None

        date_str = result.stdout.strip()
        last_date = datetime.strptime(date_str[:19], "%Y-%m-%d %H:%M:%S")
        last_date = last_date.replace(tzinfo=timezone.utc)
        days = (datetime.now(timezone.utc) - last_date).days

        result = subprocess.run(
            ["git", "-C", str(repo_path), "rev-list", "--count", "--since=7 days ago", "HEAD"],
            capture_output=True, text=True, timeout=5
        )
        recent_commits = int(result.stdout.strip()) if result.returncode == 0 else 0

        for threshold, icon, label, color in PULSE_THRESHOLDS:
            if days <= threshold:
                detail = f"{recent_commits} commits this week" if recent_commits > 0 else f"{days}d since last commit"
                return icon, label, color, detail

    except Exception:
        pass

    return "⚫", "DEAD", "dim", None


def find_git_repos(base_path, max_depth=2):
    repos = []
    base = Path(base_path).resolve()

    def _scan(path, depth):
        if depth > max_depth:
            return
        try:
            if (path / ".git").is_dir():
                repos.append(path)
                return
            for child in sorted(path.iterdir()):
                if child.is_dir() and not child.name.startswith("."):
                    _scan(child, depth + 1)
        except PermissionError:
            pass

    _scan(base, 0)
    return repos


# ─── GitHub ──────────────────────────────────────────────────────────

def fetch_github_repo(repo_slug):
    import requests
    url = f"https://api.github.com/repos/{repo_slug}"
    headers = {}
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text())
        token = cfg.get("github_token")
        if token:
            headers["Authorization"] = f"token {token}"
    try:
        resp = requests.get(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            return resp.json()
        elif resp.status_code == 404:
            console.print(f"[red]'{repo_slug}' not found.[/red]")
        elif resp.status_code == 403:
            console.print("[yellow]Rate limited. Set token: sitrep config --github-token TOKEN[/yellow]")
    except Exception as e:
        console.print(f"[red]GitHub error: {e}[/red]")
    return None


# ─── Aggregation ─────────────────────────────────────────────────────

def get_live_project_data(project):
    data = {
        "name": project["name"],
        "local_path": project["local_path"],
        "github_repo": project["github_repo"],
        "github_url": project["github_url"],
        "priority": project["priority"],
        "tags": project["tags"],
        "has_planning": False,
        "status": "unknown",
        "status_text": "",
        "description": "",
        "core_value": "",
        "progress": 0,
        "phases_done": 0,
        "phases_total": 0,
        "milestones": [],
        "shipped_milestones": [],
        "focus": "",
        "phase": "",
        "last_activity": "",
        "stopped_at": "",
        "tech_stack": "",
        "loc": "",
        "requirements_done": 0,
        "requirements_active": 0,
        "pulse_icon": "⚫",
        "pulse_label": "DEAD",
        "pulse_color": "dim",
        "pulse_detail": None,
        "git": {},
    }

    lp = project["local_path"]
    if not lp or not Path(lp).is_dir():
        return data

    # Git
    data["git"] = git_info(lp)
    pulse_icon, pulse_label, pulse_color, pulse_detail = git_pulse(lp)
    data["pulse_icon"] = pulse_icon
    data["pulse_label"] = pulse_label
    data["pulse_color"] = pulse_color
    data["pulse_detail"] = pulse_detail

    # GSD docs
    if has_planning(lp):
        data["has_planning"] = True

        state = parse_state_md(lp)
        data.update({k: v for k, v in state.items() if v})

        roadmap = parse_roadmap_md(lp)
        data.update({k: v for k, v in roadmap.items() if v or v == 0})

        project_md = parse_project_md(lp)
        data.update({k: v for k, v in project_md.items() if v})

        milestones = parse_milestones_md(lp)
        if milestones.get("shipped_milestones"):
            data["shipped_milestones"] = milestones["shipped_milestones"]

        # Infer status if STATE.md didn't set it
        if data["status"] == "unknown":
            if data["progress"] == 100:
                data["status"] = "shipped"
            elif data["progress"] > 0:
                data["status"] = "active"
            else:
                data["status"] = "planning"
    else:
        # No .planning — infer from git pulse
        if pulse_label in ("HOT", "WARM"):
            data["status"] = "active"
        elif pulse_label == "COOL":
            data["status"] = "paused"
        elif pulse_label in ("COLD", "DEAD"):
            data["status"] = "archived"

        if data["git"].get("last_commit_msg"):
            data["description"] = data["git"]["last_commit_msg"]

    return data


# ─── Display ─────────────────────────────────────────────────────────

def progress_bar_text(done, total, width=16):
    pct = round((done / total) * 100) if total > 0 else 0
    filled = round((pct / 100) * width)
    empty = width - filled
    color = "green" if pct >= 75 else "yellow" if pct >= 40 else "cyan" if pct > 0 else "dim"
    return f"[dim][[/dim][{color}]{'█' * filled}[/{color}][dim]{'░' * empty}[/dim][dim]][/dim] [{color}]{done}/{total}[/{color}]"


def days_ago(date_str):
    if not date_str:
        return "—"
    try:
        for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                dt = datetime.strptime(date_str[:19], fmt)
                dt = dt.replace(tzinfo=timezone.utc)
                days = (datetime.now(timezone.utc) - dt).days
                if days == 0: return "today"
                if days == 1: return "1d ago"
                if days < 30: return f"{days}d ago"
                if days < 365: return f"{days // 30}mo ago"
                return f"{days // 365}y ago"
            except ValueError:
                continue
    except Exception:
        pass
    return date_str


def format_status(status):
    c = STATUS_COLORS.get(status, "dim")
    i = STATUS_ICONS.get(status, "?")
    return f"[{c}]{i} {status.upper()}[/{c}]"


def format_priority(priority):
    c = PRIORITY_COLORS.get(priority, "white")
    i = PRIORITY_ICONS.get(priority, "  ")
    return f"[{c}]{i}{priority.upper()}[/{c}]"


def format_pulse(data):
    return f"[{data['pulse_color']}]{data['pulse_icon']} {data['pulse_label']}[/{data['pulse_color']}]"


def find_project(db, name_query):
    c = db.cursor()
    c.execute("SELECT * FROM projects WHERE LOWER(name) = LOWER(?)", (name_query,))
    row = c.fetchone()
    if row:
        return row
    c.execute("SELECT * FROM projects WHERE LOWER(name) LIKE LOWER(?)", (f"%{name_query}%",))
    rows = c.fetchall()
    if len(rows) == 1:
        return rows[0]
    elif len(rows) > 1:
        console.print(f"[yellow]Multiple matches for '{name_query}':[/yellow]")
        for r in rows:
            console.print(f"  • {r['name']}")
        return None
    else:
        console.print(f"[red]No project matching '{name_query}'[/red]")
        return None


# ─── Commands ────────────────────────────────────────────────────────

@click.group(invoke_without_command=True)
@click.option("--compact", "-c", is_flag=True, default=False, help="Hide progress column")
@click.pass_context
def cli(ctx, compact):
    """SITREP — Project Command Center"""
    init_db()
    ctx.ensure_object(dict)
    ctx.obj["compact"] = compact
    if ctx.invoked_subcommand is None:
        ctx.invoke(dashboard, compact=compact)


@cli.command()
@click.option("--filter", "-f", "status_filter", default="all",
              help="Filter: all, active, paused, planning, shipped, archived")
@click.option("--sort", "-s", "sort_by",
              type=click.Choice(["priority", "progress", "pulse", "name"]), default="priority")
@click.option("--compact", "-c", is_flag=True, default=False, help="Hide progress column")
def dashboard(status_filter="all", sort_by="priority", compact=False):
    """Show the project dashboard."""
    db = get_db()
    c = db.cursor()
    c.execute("SELECT * FROM projects")
    projects = c.fetchall()
    db.close()

    # Header
    console.print(BANNER)
    console.print("[dim]          PROJECT COMMAND CENTER — v2.0[/dim]", justify="center")
    console.print(DIVIDER)

    if not projects:
        console.print("\n  [dim]No projects found. Run [bold]sitrep scan ~/projects[/bold] to discover repos.[/dim]\n")
        return

    # Gather live data
    all_data = []
    for p in projects:
        data = get_live_project_data(p)
        if status_filter != "all" and data["status"] != status_filter:
            continue
        all_data.append(data)

    # Sort
    priority_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    pulse_order = {"HOT": 0, "WARM": 1, "COOL": 2, "COLD": 3, "DEAD": 4}
    if sort_by == "priority":
        all_data.sort(key=lambda d: priority_order.get(d["priority"], 2))
    elif sort_by == "progress":
        all_data.sort(key=lambda d: d["progress"], reverse=True)
    elif sort_by == "pulse":
        all_data.sort(key=lambda d: pulse_order.get(d["pulse_label"], 4))
    elif sort_by == "name":
        all_data.sort(key=lambda d: d["name"].lower())

    # Status summary
    counts = {}
    for d in all_data:
        counts[d["status"]] = counts.get(d["status"], 0) + 1

    summary_parts = []
    for s in ["active", "paused", "planning", "shipped", "archived"]:
        cnt = counts.get(s, 0)
        if cnt > 0:
            summary_parts.append(f"[{STATUS_COLORS[s]}]{STATUS_ICONS[s]} {s.upper()}:{cnt}[/{STATUS_COLORS[s]}]")
    summary_parts.append(f"[dim]TOTAL:{len(all_data)}[/dim]")
    console.print("  " + "  │  ".join(summary_parts))
    console.print(THIN_DIV)

    # Table
    table = Table(
        box=box.SIMPLE_HEAVY, border_style="dim blue",
        show_header=True, header_style="bold blue",
        padding=(0, 1), expand=True,
    )
    table.add_column("PRI", width=6, justify="center")
    table.add_column("STATUS", width=10)
    table.add_column("PULSE", width=7)
    table.add_column("PROJECT", min_width=18)
    if not compact:
        table.add_column("PROGRESS", width=24)
    table.add_column("UPDATED", width=10, justify="right")

    for d in all_data:
        updated = days_ago(d.get("last_activity", ""))
        if updated == "—" and d["git"].get("last_commit_date"):
            updated = days_ago(d["git"]["last_commit_date"][:10])

        name_str = f"[bold]{d['name']}[/bold]"
        if d["has_planning"]:
            name_str += " [dim cyan]GSD[/dim cyan]"

        if compact:
            table.add_row(
                format_priority(d["priority"]),
                format_status(d["status"]),
                format_pulse(d),
                name_str,
                f"[dim]{updated}[/dim]",
            )
        else:
            table.add_row(
                format_priority(d["priority"]),
                format_status(d["status"]),
                format_pulse(d),
                name_str,
                progress_bar_text(d["phases_done"], d["phases_total"]),
                f"[dim]{updated}[/dim]",
            )

    console.print(table)

    # Detail panels for active/high priority
    notable = [d for d in all_data if d["status"] == "active" or d["priority"] in ("critical", "high")]

    if notable:
        console.print(THIN_DIV)
        console.print("  [bold blue]ACTIVE MISSIONS[/bold blue]")
        console.print()

        for d in notable[:6]:
            lines = []

            desc = d.get("description") or d.get("core_value") or ""
            if desc:
                lines.append(f"  {desc[:100]}")

            if not compact:
                lines.append(f"  {progress_bar_text(d['phases_done'], d['phases_total'], 20)}")

            focus = d.get("focus") or d.get("stopped_at") or ""
            if focus:
                lines.append(f"  [cyan]NEXT →[/cyan] {focus}")

            gi = d["git"]
            if gi:
                git_parts = []
                if "branch" in gi:
                    git_parts.append(f"⎇ {gi['branch']}")
                if "last_commit_hash" in gi:
                    git_parts.append(f"#{gi['last_commit_hash']}")
                if "last_commit_msg" in gi:
                    git_parts.append(f'"{gi["last_commit_msg"][:40]}"')
                if gi.get("dirty", 0) > 0:
                    git_parts.append(f"[yellow]{gi['dirty']} uncommitted[/yellow]")
                if git_parts:
                    lines.append(f"  [dim]GIT →[/dim] {' │ '.join(git_parts)}")

            if d["github_url"]:
                lines.append(f"  [dim]REPO →[/dim] [blue]{d['github_url']}[/blue]")

            if d["tags"]:
                tags = [f"[dim blue]#{t.strip()}[/dim blue]" for t in d["tags"].split(",") if t.strip()]
                lines.append(f"  {' '.join(tags)}")

            sc = STATUS_COLORS.get(d["status"], "white")
            console.print(Panel(
                "\n".join(lines),
                title=f"[bold]{d['name']}[/bold]",
                subtitle=f"[{sc}]{d['status'].upper()}[/{sc}] │ {format_priority(d['priority'])} │ {format_pulse(d)}",
                border_style="dim blue",
                padding=(0, 1),
            ))

    console.print(THIN_DIV)
    now = datetime.now()
    console.print(f"  [dim]SITREP SYSTEMS NOMINAL │ {now.strftime('%Y-%m-%d %H:%M:%S')} EST[/dim]")
    console.print()


@cli.command()
@click.argument("name")
def show(name):
    """Show detailed project view (reads .planning docs live)."""
    db = get_db()
    project = find_project(db, name)
    db.close()
    if not project:
        return

    d = get_live_project_data(project)
    console.print()

    lines = []

    if d.get("description"):
        lines.append(f"  [dim]DESC:[/dim]     {d['description']}")
    if d.get("core_value"):
        lines.append(f"  [dim]VALUE:[/dim]    {d['core_value']}")
    lines.append(f"  [dim]STATUS:[/dim]   {format_status(d['status'])}" + (f" — {d.get('status_text', '')}" if d.get('status_text') else ""))
    lines.append(f"  [dim]PRIORITY:[/dim] {format_priority(d['priority'])}")
    lines.append(f"  [dim]PULSE:[/dim]    {format_pulse(d)}" + (f" ({d['pulse_detail']})" if d.get('pulse_detail') else ""))
    lines.append(f"  [dim]PROGRESS:[/dim] {progress_bar_text(d['phases_done'], d['phases_total'], 24)}")

    if d.get("focus"):
        lines.append(f"  [dim]FOCUS:[/dim]    [cyan]{d['focus']}[/cyan]")
    if d.get("stopped_at"):
        lines.append(f"  [dim]RESUME:[/dim]   {d['stopped_at']}")
    if d.get("phase"):
        lines.append(f"  [dim]PHASE:[/dim]    {d['phase']}")
    if d.get("tech_stack"):
        lines.append(f"  [dim]STACK:[/dim]    {d['tech_stack'][:80]}")
    if d.get("loc"):
        lines.append(f"  [dim]LOC:[/dim]      {d['loc']}")
    if d.get("requirements_done"):
        lines.append(f"  [dim]REQS:[/dim]     {d['requirements_done']} validated, {d.get('requirements_active', 0)} active")

    lines.append(f"  [dim]PATH:[/dim]     {d['local_path'] or '—'}")
    if d["github_url"]:
        lines.append(f"  [dim]GITHUB:[/dim]   [blue]{d['github_url']}[/blue]")
    if d["tags"]:
        tags = [f"[dim blue]#{t.strip()}[/dim blue]" for t in d["tags"].split(",") if t.strip()]
        lines.append(f"  [dim]TAGS:[/dim]     {' '.join(tags)}")

    # Milestones from ROADMAP
    if d.get("milestones"):
        lines.append("")
        lines.append("  [bold blue]─── MILESTONES ───[/bold blue]")
        for ms in d["milestones"]:
            lines.append(f"  {ms}")

    # Shipped milestone details
    if d.get("shipped_milestones"):
        lines.append("")
        lines.append("  [bold blue]─── SHIPPED ───[/bold blue]")
        for ms in d["shipped_milestones"]:
            date_str = ms.get("shipped_date", "")
            loc = ms.get("loc", "")
            loc_str = f" │ {loc} LOC" if loc else ""
            lines.append(f"  [green]✔[/green] {ms['name']}  [dim]{date_str}{loc_str}[/dim]")
            if ms.get("summary"):
                lines.append(f"    [dim]{ms['summary'][:100]}[/dim]")

    # Git
    gi = d["git"]
    if gi:
        lines.append("")
        lines.append("  [bold blue]─── GIT ───[/bold blue]")
        if "branch" in gi:
            lines.append(f"  [dim]BRANCH:[/dim]  {gi['branch']}")
        if "last_commit_hash" in gi:
            lines.append(f"  [dim]COMMIT:[/dim]  #{gi['last_commit_hash']} — {gi.get('last_commit_msg', '')}")
        if "last_commit_date" in gi:
            lines.append(f"  [dim]DATE:[/dim]    {gi['last_commit_date']}")
        if "dirty" in gi:
            if gi["dirty"] > 0:
                lines.append(f"  [dim]STATUS:[/dim]  [yellow]{gi['dirty']} uncommitted changes[/yellow]")
            else:
                lines.append(f"  [dim]STATUS:[/dim]  [green]clean[/green]")

    sc = STATUS_COLORS.get(d["status"], "white")
    console.print(Panel(
        "\n".join(lines),
        title=f"[bold]{d['name']}[/bold]",
        subtitle=f"[{sc}]{d['status'].upper()}[/{sc}] │ {format_priority(d['priority'])} │ {format_pulse(d)}",
        border_style="blue",
        padding=(1, 1),
    ))
    console.print()


@cli.command("set")
@click.argument("name")
@click.option("--priority", "-p", type=click.Choice(PRIORITIES, case_sensitive=False))
@click.option("--tags", "-t", help="Tags (comma-separated)")
def set_cmd(name, priority, tags):
    """Set priority or tags (the only manual fields)."""
    db = get_db()
    project = find_project(db, name)
    if not project:
        db.close()
        return

    updates = []
    params = []
    if priority:
        updates.append("priority = ?")
        params.append(priority.lower())
    if tags is not None:
        updates.append("tags = ?")
        params.append(tags)

    if not updates:
        console.print("[yellow]Specify --priority and/or --tags[/yellow]")
        db.close()
        return

    params.append(project["id"])
    db.execute(f"UPDATE projects SET {', '.join(updates)} WHERE id = ?", params)
    db.commit()
    console.print(f"[green]✔ Updated '{project['name']}'[/green]")
    db.close()


@cli.command()
@click.argument("path", default=".", type=click.Path(exists=True))
@click.option("--depth", default=2, help="Max directory depth to scan")
def scan(path, depth):
    """Scan for git repos and import them."""
    console.print(f"\n[bold blue]SCANNING:[/bold blue] {Path(path).resolve()}")
    console.print(THIN_DIV)

    repos = find_git_repos(path, max_depth=depth)
    if not repos:
        console.print("  [dim]No git repositories found.[/dim]\n")
        return

    db = get_db()
    c = db.cursor()
    c.execute("SELECT local_path FROM projects WHERE local_path != ''")
    existing_paths = {row["local_path"] for row in c.fetchall()}

    for repo_path in repos:
        repo_str = str(repo_path)
        name = repo_path.name
        gi = git_info(repo_path)
        has_gsd = has_planning(repo_str)

        gsd_mark = "[green]GSD[/green]" if has_gsd else "[dim]---[/dim]"
        status_mark = "[green]✔ TRACKED[/green]" if repo_str in existing_paths else "[yellow]● NEW[/yellow]"
        branch = gi.get("branch", "?")
        dirty = gi.get("dirty", 0)
        dirty_mark = f"[yellow]+{dirty}[/yellow]" if dirty else "[green]clean[/green]"

        console.print(f"  {status_mark}  {gsd_mark}  {name:25s}  ⎇ {branch:15s}  {dirty_mark}")

        if repo_str not in existing_paths:
            if click.confirm(f"    Import '{name}'?", default=True):
                remote = gi.get("remote", "")
                github_repo = ""
                github_url = ""
                if "github.com" in remote:
                    parts = remote.replace("https://github.com/", "").replace("git@github.com:", "").replace(".git", "")
                    github_repo = parts
                    github_url = f"https://github.com/{parts}"

                try:
                    c.execute("""
                        INSERT INTO projects (name, local_path, github_repo, github_url, priority, tags, created_at)
                        VALUES (?, ?, ?, ?, 'medium', '', ?)
                    """, (name, repo_str, github_repo, github_url, now_iso()))
                    db.commit()
                    console.print(f"    [green]✔ Added '{name}'[/green]")
                except sqlite3.IntegrityError:
                    console.print(f"    [dim]'{name}' already exists, skipping.[/dim]")

    console.print()
    db.close()


@cli.command()
@click.argument("repo_slug")
def github(repo_slug):
    """Import a project from GitHub."""
    console.print(f"\n[dim]Fetching {repo_slug}...[/dim]")
    data = fetch_github_repo(repo_slug)
    if not data:
        return

    name = data["name"]
    topics = data.get("topics", [])
    tags = ",".join(topics[:5]) if topics else ""
    github_url = data.get("html_url", "")

    db = get_db()
    try:
        db.execute("""
            INSERT INTO projects (name, local_path, github_repo, github_url, priority, tags, created_at)
            VALUES (?, '', ?, ?, 'medium', ?, ?)
        """, (name, repo_slug, github_url, tags, now_iso()))
        db.commit()
        console.print(f"[green]✔ Imported '{name}'[/green]")
        console.print(f"  [dim]{github_url}[/dim]\n")
    except sqlite3.IntegrityError:
        console.print(f"[yellow]'{name}' already exists.[/yellow]")
    finally:
        db.close()


@cli.command("export")
def export_data():
    """Export all project data as JSON (includes live GSD + git data)."""
    db = get_db()
    c = db.cursor()
    c.execute("SELECT * FROM projects")
    projects = c.fetchall()
    db.close()

    output = []
    for p in projects:
        d = get_live_project_data(p)
        d["git"] = dict(d["git"]) if d["git"] else {}
        output.append(d)

    outfile = f"sitrep-export-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
    Path(outfile).write_text(json.dumps(output, indent=2, default=str))
    console.print(f"[green]✔ Exported {len(output)} projects to {outfile}[/green]")


@cli.command()
@click.option("--github-token", help="Set GitHub personal access token")
def config(github_token):
    """Show or set config."""
    APP_DIR.mkdir(parents=True, exist_ok=True)
    cfg = {}
    if CONFIG_PATH.exists():
        cfg = json.loads(CONFIG_PATH.read_text())

    if github_token:
        cfg["github_token"] = github_token
        CONFIG_PATH.write_text(json.dumps(cfg, indent=2))
        console.print("[green]✔ GitHub token saved.[/green]")
    else:
        console.print("\n[bold blue]SITREP CONFIG[/bold blue]")
        console.print(f"  [dim]DB:[/dim]     {DB_PATH}")
        console.print(f"  [dim]CONFIG:[/dim] {CONFIG_PATH}")
        gh = "set" if cfg.get("github_token") else "not set"
        console.print(f"  [dim]GITHUB:[/dim] {gh}")

        db = get_db()
        c = db.cursor()
        c.execute("SELECT COUNT(*) as cnt FROM projects")
        cnt = c.fetchone()["cnt"]
        gsd_count = 0
        c.execute("SELECT local_path FROM projects WHERE local_path != ''")
        for row in c.fetchall():
            if has_planning(row["local_path"]):
                gsd_count += 1
        db.close()

        console.print(f"  [dim]PROJECTS:[/dim] {cnt} tracked ({gsd_count} with GSD .planning)")
        console.print()


if __name__ == "__main__":
    cli()
