#!/usr/bin/env python3
"""GALILEO Monitor Lite — read-only, stdlib only.

Collects CPU/RAM/disk, GPU (nvidia-smi), Docker containers/volumes,
Ollama models, failed systemd units. Stores history in SQLite and
serves a one-page dashboard on 127.0.0.1 (use via Tailscale/SSH tunnel).
No managing actions: observation only.
"""
import argparse, json, os, shutil, sqlite3, subprocess, time, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

DB = os.environ.get("GALILEO_MONITOR_DB", os.path.expanduser("~/.local/share/galileo-monitor/history.db"))
OLLAMA = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")

# Alert thresholds — starting values, tune to taste.
DISK_WARN_PCT = 85        # disk used % -> warning
DISK_CRIT_PCT = 92        # disk used % -> critical
GPU_TEMP_WARN_C = 83      # GPU temperature °C -> warning
VRAM_WARN_PCT = 95        # VRAM used % -> warning
RAM_WARN_PCT = 90         # RAM used % -> warning

def run(cmd, timeout=5):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:
        return None

def cpu_ram():
    load = os.getloadavg()[0]
    mem = {}
    try:
        for line in open("/proc/meminfo"):
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0]) * 1024
    except Exception:
        pass
    total, avail = mem.get("MemTotal", 0), mem.get("MemAvailable", 0)
    return {"load1": round(load, 2), "cpu_count": os.cpu_count(),
            "ram_total_gb": round(total / 1e9, 1),
            "ram_used_pct": round(100 * (1 - avail / total), 1) if total else None}

def disk(path="/"):
    u = shutil.disk_usage(path)
    return {"path": path, "total_gb": round(u.total / 1e9, 1),
            "free_gb": round(u.free / 1e9, 1),
            "used_pct": round(100 * u.used / u.total, 1)}

def gpu():
    out = run(["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total",
               "--format=csv,noheader,nounits"])
    if not out:
        return {"available": False}
    p = [x.strip() for x in out.splitlines()[0].split(",")]
    return {"available": True, "name": p[0], "temp_c": float(p[1]),
            "util_pct": float(p[2]), "vram_used_gb": round(float(p[3]) / 1024, 1),
            "vram_total_gb": round(float(p[4]) / 1024, 1)}

def docker():
    out = run(["docker", "ps", "-a", "--format", "{{json .}}"])
    if out is None:
        return {"available": False}
    containers = []
    for line in out.splitlines():
        try:
            c = json.loads(line)
            containers.append({"name": c.get("Names"), "image": c.get("Image"),
                               "status": c.get("Status"), "state": c.get("State")})
        except Exception:
            pass
    vols = run(["docker", "volume", "ls", "-q"])
    running = [c for c in containers if c["state"] == "running"]
    # Only running containers go to the dashboard/history: a host with many
    # stopped containers would otherwise flood both. Totals keep the rest visible.
    return {"available": True, "containers": running,
            "running": len(running), "total": len(containers),
            "exited": len(containers) - len(running),
            "volumes": len(vols.splitlines()) if vols else 0}

def ollama():
    try:
        with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=3) as r:
            data = json.load(r)
        return {"available": True,
                "models": [m["name"] for m in data.get("models", [])]}
    except Exception:
        return {"available": False, "models": []}

def systemd_failed():
    out = run(["systemctl", "--failed", "--no-legend", "--plain"])
    if out is None:
        return {"available": False, "failed": []}
    return {"available": True,
            "failed": [l.split()[0] for l in out.splitlines() if l.strip()]}

def previous_running():
    """Running-container count from the latest stored snapshot, or None."""
    if DB == ":memory:" or not os.path.exists(DB):
        return None
    try:
        con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
        row = con.execute(
            "SELECT data FROM snapshots ORDER BY ts DESC LIMIT 1").fetchone()
        con.close()
        if row:
            return json.loads(row[0]).get("docker", {}).get("running")
    except Exception:
        pass
    return None

def evaluate_alerts(snap, prev_running=None):
    alerts = []
    def add(level, message):
        alerts.append({"level": level, "message": message})
    d = snap["disk"]["used_pct"]
    if d >= DISK_CRIT_PCT:
        add("critical", f"Disk {snap['disk']['path']} is {d}% full "
                        f"({snap['disk']['free_gb']} GB free)")
    elif d >= DISK_WARN_PCT:
        add("warning", f"Disk {snap['disk']['path']} is {d}% full "
                       f"({snap['disk']['free_gb']} GB free)")
    ram = snap["host"].get("ram_used_pct")
    if ram is not None and ram >= RAM_WARN_PCT:
        add("warning", f"RAM usage is {ram}%")
    g = snap["gpu"]
    if g.get("available"):
        if g["temp_c"] >= GPU_TEMP_WARN_C:
            add("warning", f"GPU temperature is {g['temp_c']:.0f}°C")
        if g["vram_total_gb"]:
            vram_pct = 100 * g["vram_used_gb"] / g["vram_total_gb"]
            if vram_pct >= VRAM_WARN_PCT:
                add("warning", f"VRAM usage is {vram_pct:.0f}% "
                               f"({g['vram_used_gb']}/{g['vram_total_gb']} GB)")
    dk = snap["docker"]
    if not dk.get("available"):
        add("critical", "Docker is unavailable")
    elif prev_running is not None and dk["running"] < prev_running:
        add("warning", f"Running container count dropped: "
                       f"{prev_running} → {dk['running']}")
    if not snap["ollama"].get("available"):
        add("critical", "Ollama is unavailable")
    failed = snap["systemd"].get("failed") or []
    if failed:
        add("warning", f"Failed systemd units: {', '.join(failed)}")
    return alerts

def collect():
    snap = {"ts": int(time.time()), "host": cpu_ram(), "disk": disk(),
            "gpu": gpu(), "docker": docker(), "ollama": ollama(),
            "systemd": systemd_failed()}
    snap["alerts"] = evaluate_alerts(snap, previous_running())
    return snap

def store(snap):
    if DB == ":memory:":
        return
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS snapshots (ts INTEGER, data TEXT)")
    con.execute("INSERT INTO snapshots VALUES (?, ?)", (snap["ts"], json.dumps(snap)))
    con.execute("DELETE FROM snapshots WHERE ts < ?", (snap["ts"] - 7 * 86400,))
    con.commit(); con.close()

PAGE = """<!doctype html><meta charset=utf-8><title>GALILEO Monitor</title>
<meta name=viewport content="width=device-width,initial-scale=1">
<style>body{font-family:system-ui;background:#0f1419;color:#e6edf3;margin:2rem}
.card{background:#1a222c;border-radius:12px;padding:1rem 1.2rem;margin:.6rem 0}
b{font-size:1.4rem}.bad{color:#ff7b72}.ok{color:#3fb950}small{color:#8b949e}
.alert{border-radius:12px;padding:1rem 1.2rem;margin:.6rem 0;font-weight:600}
.alert.critical{background:#3d1a1a;border:1px solid #ff7b72;color:#ffb4ab}
.alert.warning{background:#3a2f14;border:1px solid #d29922;color:#f0c674}</style>
<h1>GALILEO</h1><div id=app>loading…</div>
<script>
async function tick(){const d=await(await fetch('/api')).json();
const g=d.gpu,dk=d.docker,ol=d.ollama;
app.innerHTML=`${(d.alerts||[]).map(a=>
`<div class="alert ${a.level}">${a.level=='critical'?'🔴':'🟡'} ${a.message}</div>`).join('')}
<div class=card>CPU load <b>${d.host.load1}</b> / ${d.host.cpu_count} cores ·
RAM <b>${d.host.ram_used_pct}%</b> of ${d.host.ram_total_gb} GB</div>
<div class=card>Disk ${d.disk.path} <b>${d.disk.used_pct}%</b> used ·
${d.disk.free_gb} GB free</div>
<div class=card>GPU ${g.available?`<b>${g.util_pct}%</b> · ${g.temp_c}°C ·
VRAM ${g.vram_used_gb}/${g.vram_total_gb} GB · <small>${g.name}</small>`:'<span class=bad>unavailable</span>'}</div>
<div class=card>Docker ${dk.available?`<b>${dk.running}</b> running ·
${dk.total} total · ${dk.exited} exited · ${dk.volumes} volumes`:'<span class=bad>unavailable</span>'}
${dk.available?dk.containers.map(c=>`<div><small>${c.state=='running'?'🟢':'⚪'} ${c.name} — ${c.status}</small></div>`).join(''):''}</div>
<div class=card>Ollama ${ol.available?`<span class=ok>up</span> · ${ol.models.join(', ')}`:'<span class=bad>down</span>'}</div>
<div class=card>systemd failed: ${d.systemd.failed.length?
`<span class=bad>${d.systemd.failed.join(', ')}</span>`:'<span class=ok>none</span>'}</div>
<small>updated ${new Date(d.ts*1000).toLocaleTimeString()} · read-only</small>`}
tick();setInterval(tick,5000)</script>"""

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api":
            snap = collect(); store(snap)
            body, ct = json.dumps(snap).encode(), "application/json"
        else:
            body, ct = PAGE.encode(), "text/html; charset=utf-8"
        self.send_response(200); self.send_header("Content-Type", ct)
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="print one snapshot as JSON and exit")
    ap.add_argument("--check", action="store_true",
                    help="print alerts; exit 0 if no critical, 2 if critical (for cron)")
    ap.add_argument("--port", type=int, default=8765)
    a = ap.parse_args()
    if a.check:
        snap = collect(); store(snap)
        for alert in snap["alerts"]:
            print(f"{alert['level'].upper()}: {alert['message']}")
        if not snap["alerts"]:
            print("OK: no alerts")
        raise SystemExit(2 if any(x["level"] == "critical"
                                  for x in snap["alerts"]) else 0)
    elif a.once:
        print(json.dumps(collect(), indent=2, ensure_ascii=False))
    else:
        print(f"GALILEO Monitor Lite: http://127.0.0.1:{a.port}  (Ctrl+C to stop)")
        HTTPServer(("127.0.0.1", a.port), H).serve_forever()
