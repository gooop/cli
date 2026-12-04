#!/usr/bin/env python3
"""Plane story status, one tab per project (←/→ to switch). Needs PLANE_API_KEY in the environment."""
import json, os, select, shutil, signal, sys, termios, time, tty, urllib.request

BASE = "http://plane.anchovy-trout.ts.net/api/v1/workspaces/homelab"
KEY = os.environ["PLANE_API_KEY"]
BULLETS = {"completed": "\033[38;2;78;186;101m●", "started": "\033[33m●", "unstarted": "\033[90m●", "backlog": "\033[90m○"}


def get(path):
    req = urllib.request.Request(BASE + path, headers={"X-API-Key": KEY})
    return json.load(urllib.request.urlopen(req, timeout=10))


def fetch(pid):
    base = f"/projects/{pid}"
    groups = {s["id"]: s["group"] for s in get(base + "/states/")["results"]}
    items, path = [], base + "/issues/?per_page=100"
    while True:
        page = get(path)
        items += page["results"]
        if not page["next_page_results"]:
            break
        path = f"{base}/issues/?per_page=100&cursor={page['next_cursor']}"
    by = {g: [] for g in BULLETS}
    for i in items:
        if groups.get(i["state"]) in by:
            by[groups[i["state"]]].append(i)
    by["completed"].sort(key=lambda i: i["completed_at"] or "", reverse=True)
    for g in ("started", "unstarted", "backlog"):
        by[g].sort(key=lambda i: i["sequence_id"])
    return by


def allocate(rows, n):
    """rows free lines, n = counts per group -> lines per group."""
    ip = min(n["started"], 2, rows); rows -= ip
    done = min(n["completed"], 3, rows); rows -= done
    more = min(n["started"] - ip, 3, rows); ip += more; rows -= more
    todo = min(n["unstarted"], rows); rows -= todo
    return {"completed": done, "started": ip, "unstarted": todo, "backlog": min(n["backlog"], rows)}


n = {"completed": 9, "started": 9, "unstarted": 9, "backlog": 9}
assert allocate(2, n) == {"completed": 0, "started": 2, "unstarted": 0, "backlog": 0}
assert allocate(3, n) == {"completed": 1, "started": 2, "unstarted": 0, "backlog": 0}
assert allocate(8, n) == {"completed": 3, "started": 5, "unstarted": 0, "backlog": 0}
assert allocate(12, n) == {"completed": 3, "started": 5, "unstarted": 4, "backlog": 0}
assert allocate(5, dict(n, started=0)) == {"completed": 3, "started": 0, "unstarted": 2, "backlog": 0}


def tabs(projects, sel):
    """3-line row of boxed project names; the selected one is bright."""
    rows = ["", "", ""]
    for i, p in enumerate(projects):
        name = f" {p['name']} "
        c = "\033[1;36m" if i == sel else "\033[90m"
        for r, line in enumerate(("┌" + "─" * len(name) + "┐", "│" + name + "│", "└" + "─" * len(name) + "┘")):
            rows[r] += c + line + "\033[0m"
    return rows  # shortcut: overflowing tabs wrap/clip by terminal, add scrolling if projects outgrow the width


def draw(projects, sel, by):
    cols, rows = shutil.get_terminal_size()
    head = tabs(projects, sel)
    body = []
    if by:
        take = allocate(rows - 1 - len(head), {g: len(v) for g, v in by.items()})  # -1 keeps the cursor line from scrolling
        body = [f"{BULLETS[g]}\033[0m {i['name'][:cols - 2]}" for g in BULLETS for i in by[g][:take[g]]]
    sys.stdout.write("\033[H\033[2J" + "\n".join(head + body))
    sys.stdout.flush()


def draw_error(err):
    cols, rows = shutil.get_terminal_size()
    msg, sub = "✗ Could not reach Plane.", str(err)[:cols]
    pad = lambda s: " " * max(0, (cols - len(s)) // 2)
    sys.stdout.write("\033[H\033[2J" + "\n" * max(0, rows // 2 - 1)
                     + f"{pad(msg)}\033[31m✗\033[0m{msg[1:]}\n{pad(sub)}\033[90m{sub}\033[0m")
    sys.stdout.flush()


projects, sel, cache, err = [], 0, {}, None
resized, start = False, time.monotonic()


def redraw():
    draw_error(err) if err else draw(projects, sel, cache.get(projects[sel]["id"]) if projects else None)


def on_resize(*_):
    global resized
    resized = True
    redraw()


def wait_for_key(timeout):
    """Wait up to timeout for ←/→; returns -1, +1 or None."""
    end = time.monotonic() + timeout
    while (left := end - time.monotonic()) > 0:
        if select.select([sys.stdin], [], [], left)[0]:
            key = os.read(sys.stdin.fileno(), 16)
            if key in (b"\x1b[D", b"\x1bOD"):
                return -1
            if key in (b"\x1b[C", b"\x1bOC"):
                return 1
    return None


signal.signal(signal.SIGWINCH, on_resize)  # re-layout immediately on resize
tty_state = termios.tcgetattr(sys.stdin)
tty.setcbreak(sys.stdin)  # read arrow keys without Enter, no echo

try:
    while True:
        try:
            projects = get("/projects/")["results"]
            sel = min(sel, len(projects) - 1)
            if projects:
                cache[projects[sel]["id"]] = fetch(projects[sel]["id"])
            err = None
        except Exception as e:  # keep polling through outages; next success redraws the list
            err = e
        # A new pane starts at 80x24 and gets its real size up to ~0.5s later: don't paint the wrong one.
        while not resized and time.monotonic() - start < 0.6:
            time.sleep(0.01)
        redraw()
        if (step := wait_for_key(15)) and projects:
            sel = (sel + step) % len(projects)
            redraw()  # show the switch instantly (cached list if any), then refetch
except KeyboardInterrupt:
    pass
finally:
    termios.tcsetattr(sys.stdin, termios.TCSADRAIN, tty_state)
