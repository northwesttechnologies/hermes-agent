#!/usr/bin/env python3
"""One-shot health check for Aaron's FortiGate + Synology NAS.

Checks: ICMP reachability, SSH CLI smoke test (plink, creds from
~/.hermes/infrastructure.yaml), NAS volume free %, FortiGate ARP entry count.

Usage:
    python3 check_infra.py           # human summary, exit 0 ok / 1 any fail
    python3 check_infra.py --json    # machine-readable (for cron wiring)

No sudo, no writes on the devices; read-only diagnose/show commands only.
"""
import json
import os
import re
import subprocess
import sys
import time

YAML_PATH = os.path.expanduser("~/.hermes/infrastructure.yaml")


def creds(block_name: str) -> dict:
    text = open(YAML_PATH, encoding="utf-8").read()
    m = re.search(rf"^{block_name}:\n(.*?)(?=^\S|\Z)", text, re.M | re.S)
    if not m:
        sys.exit(f"no {block_name} block in {YAML_PATH}")
    block = m.group(1)

    def field(name):
        mm = re.search(rf"^\s*{name}:\s*(.+)$", block, re.M)
        return mm.group(1).strip().strip('"') if mm else None

    c = {k: field(k) for k in ("host", "user", "password", "hostkey")}
    if not all(c.values()):
        sys.exit(f"incomplete {block_name} credentials in {YAML_PATH}")
    return c


def plink(c: dict, remote_cmd: str, timeout: int = 60) -> str:
    r = subprocess.run(
        ["plink", "-ssh", "-batch", "-pw", c["password"], "-l", c["user"],
         "-hostkey", c["hostkey"], c["host"], remote_cmd],
        capture_output=True, text=True, timeout=timeout,
    )
    if r.returncode != 0:
        raise RuntimeError(f"plink rc={r.returncode}: {r.stderr.strip()[:200]}")
    return r.stdout


def ping(host: str) -> float:
    t0 = time.monotonic()
    r = subprocess.run(["ping", "-c1", "-W2", host], capture_output=True, text=True)
    rtt = (time.monotonic() - t0) * 1000
    return rtt if r.returncode == 0 else -1.0


def check_fw() -> dict:
    out = {"device": "fortigate", "host": None, "ok": False, "checks": {}}
    c = creds("fortinet")
    out["host"] = c["host"]
    out["checks"]["ping"] = ping(c["host"]) >= 0
    try:
        status = plink(c, "get system status")
        m = re.search(r"Version:\s*(.+)", status)
        out["checks"]["ssh_cli"] = bool(m)
        out["firmware"] = m.group(1).strip() if m else None
        arp = plink(c, "diagnose ip arp list")
        entries = [l for l in arp.splitlines() if re.search(r"ifname=\S+\s+\d+\.\d+\.\d+\.\d+", l)]
        out["checks"]["arp_read"] = len(entries) > 0
        out["arp_entries"] = len(entries)
    except Exception as e:  # noqa: BLE001
        out["checks"]["ssh_cli"] = False
        out["error"] = str(e)
    out["ok"] = all(out["checks"].values())
    return out


def check_nas() -> dict:
    out = {"device": "synology", "host": None, "ok": False, "checks": {}}
    c = creds("synology")
    out["host"] = c["host"]
    out["checks"]["ping"] = ping(c["host"]) >= 0
    try:
        df = plink(c, "df -h /volume1")
        m = re.search(r"\s(\d+)%\s+/volume1", df)
        used_pct = int(m.group(1)) if m else None
        out["checks"]["ssh_cli"] = used_pct is not None
        out["volume1_used_pct"] = used_pct
        # Alert threshold: volume getting tight.
        out["checks"]["volume_headroom"] = used_pct is not None and used_pct < 85
    except Exception as e:  # noqa: BLE001
        out["checks"]["ssh_cli"] = False
        out["error"] = str(e)
    out["ok"] = all(out["checks"].values())
    return out


def main() -> int:
    as_json = "--json" in sys.argv
    fw, nas = check_fw(), check_nas()
    ok = fw["ok"] and nas["ok"]
    if as_json:
        print(json.dumps({"ok": ok, "fortigate": fw, "synology": nas}, indent=2))
    else:
        for d in (fw, nas):
            marks = " ".join(f"{k}={'ok' if v else 'FAIL'}" for k, v in d["checks"].items())
            extra = ""
            if d.get("firmware"):
                extra = f" fw={d['firmware']}"
            if d.get("volume1_used_pct") is not None:
                extra = f" vol1={d['volume1_used_pct']}% used"
            if d.get("arp_entries") is not None:
                extra += f" arp={d['arp_entries']}"
            print(f"{d['device']} ({d['host']}): {'OK' if d['ok'] else 'FAIL'}  {marks}{extra}")
            if d.get("error"):
                print(f"  error: {d['error']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
