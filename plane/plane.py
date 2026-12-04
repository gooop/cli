#!/usr/bin/env python3
"""Plane story status for the GymApp project. Needs PLANE_API_KEY in the environment."""
import json, os, shutil, signal, sys, time, urllib.request

BASE = "http://plane.anchovy-trout.ts.net/api/v1/workspaces/homelab/projects/5bcbb3fa-6ee0-414e-839d-9f1d5503e37f"
KEY = os.environ["PLANE_API_KEY"]
BULLETS = {"completed": "\033[38;2;78;186;101m●", "started": "\033[33m●", "unstarted": "\033[90m●", "backlog": "\033[90m○"}


def get(path):
    req = urllib.request.Request(BASE + path, headers={"X-API-Key": KEY})
    return json.load(urllib.request.urlopen(req, timeout=10))


def fetch():
    groups = {s["id"]: s["group"] for s in get("/states/")["results"]}
    items, path = [], "/issues/?per_page=100"
    while True:
        page = get(path)
        items += page["results"]
        if not page["next_page_results"]:
            break
        path = f"/issues/?per_page=100&cursor={page['next_cursor']}"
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


def draw(by):
    cols, rows = shutil.get_terminal_size()
    take = allocate(rows - 1, {g: len(v) for g, v in by.items()})  # -1 keeps the cursor line from scrolling
    lines = [f"{BULLETS[g]}\033[0m {i['name'][:cols - 2]}" for g in BULLETS for i in by[g][:take[g]]]
    sys.stdout.write("\033[H\033[2J" + "\n".join(lines))
    sys.stdout.flush()


def draw_error(err):
    cols, rows = shutil.get_terminal_size()
    msg, sub = "✗ Could not reach Plane.", str(err)[:cols]
    pad = lambda s: " " * max(0, (cols - len(s)) // 2)
    sys.stdout.write("\033[H\033[2J" + "\n" * max(0, rows // 2 - 1)
                     + f"{pad(msg)}\033[31m✗\033[0m{msg[1:]}\n{pad(sub)}\033[90m{sub}\033[0m")
    sys.stdout.flush()


redraw, resized, start = (lambda: None), False, time.monotonic()


def on_resize(*_):
    global resized
    resized = True
    redraw()


signal.signal(signal.SIGWINCH, on_resize)  # re-layout immediately on resize

try:
    while True:
        try:
            by = fetch()
            redraw = lambda: draw(by)
        except Exception as e:  # keep polling through outages; next success redraws the list
            redraw = lambda e=e: draw_error(e)  # bind now: `e` is unset after the except block
        # A new pane starts at 80x24 and gets its real size up to ~0.5s later: don't paint the wrong one.
        while not resized and time.monotonic() - start < 0.6:
            time.sleep(0.01)
        redraw()
        time.sleep(5)
except KeyboardInterrupt:
    pass
