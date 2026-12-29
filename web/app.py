"""Local web UI for mini_unionfs. It runs commands, so it only listens on 127.0.0.1."""
import os, re, subprocess
from pathlib import Path
from flask import Flask, abort, flash, redirect, render_template, request, url_for

PROJECT = Path(__file__).resolve().parent.parent
ROOT = Path.home() / "unionfs_workspaces"
app = Flask(__name__)
app.secret_key = os.urandom(16)


def workspace(name):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name):
        abort(400, "Use letters, numbers, - or _ in names.")
    return ROOT / name


def run(*cmd):
    try:
        p = subprocess.run(cmd, cwd=PROJECT, capture_output=True, text=True, timeout=120)
        return p.returncode == 0, re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", p.stdout + p.stderr)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)


def files(path):
    if not path.is_dir():
        return []
    return sorted(str(p.relative_to(path)) + ("/" if p.is_dir() else "") for p in path.rglob("*"))


@app.before_request
def local_only():
    # Block DNS rebinding and cross-site form posts
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        abort(403)
    origin = request.headers.get("Origin")
    if request.method == "POST" and origin and origin != request.host_url.rstrip("/"):
        abort(403)


@app.get("/")
def index(output=None):
    spaces = []
    for ws in sorted(ROOT.glob("*")) if ROOT.exists() else []:
        mounted = os.path.ismount(ws / "mount")
        layers = {d: files(ws / d) for d in ("lower", "upper", "mount") if d != "mount" or mounted}
        spaces.append((ws.name, mounted, layers))
    return render_template("index.html", spaces=spaces, output=output)


@app.post("/create")
def create():
    ws = workspace(request.form["name"])
    for d in ("lower", "upper", "mount"):
        (ws / d).mkdir(parents=True, exist_ok=True)
    return redirect(url_for("index"))


@app.post("/<name>/<action>")
def act(name, action):
    ws = workspace(name)
    if not ws.is_dir():
        abort(404)
    mounted = os.path.ismount(ws / "mount")
    if action == "mount" and not mounted:
        ok, out = run("make")
        if ok:
            # No pipes: the FUSE daemon would hold them open
            ok = subprocess.run([str(PROJECT / "mini_unionfs"), "-o",
                                 f"lower={ws/'lower'},upper={ws/'upper'}", str(ws / "mount")],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=20).returncode == 0
        flash("Mounted." if ok else f"Mount failed. Check that FUSE3 is installed. {out}")
    elif action == "unmount" and mounted:
        ok, out = run("fusermount3", "-u", str(ws / "mount"))
        flash("Unmounted." if ok else f"Unmount failed: {out}")
    elif action == "add":
        rel = request.form["path"]
        lower = (ws / "lower").resolve()
        target = (lower / rel).resolve()
        if mounted or lower not in target.parents:
            flash("Unmount first, and use a path inside the lower layer.")
        else:
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(request.form.get("content", "") + "\n")
                flash(f"Added {rel}.")
            except OSError as e:
                flash(f"Could not add the file: {e.strerror}")
    return redirect(url_for("index"))


@app.post("/test")
def test():
    ok, out = run("bash", "test_unionfs.sh")
    return index(output=("All tests passed" if ok else "Tests failed", out))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)
