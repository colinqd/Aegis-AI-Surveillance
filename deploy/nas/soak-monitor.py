#!/usr/bin/env python3
"""Samples a device over a long run and records the trend.

A soak test asks one question that no short test can answer: does anything degrade slowly? Memory
can creep, uploads can begin failing, segments can stop being finalised - all invisible in a
five-minute window.

The script appends a sample line to JSONL rather than rewriting a document, so a crash or a
reboot loses nothing already measured. It never restarts the app; see perf-baseline.py for why
that matters.

Usage:
    python soak-monitor.py --device 192.168.110.7:37005 --hours 24 --out soak.jsonl
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def adb(device: str, *args: str) -> str:
    return subprocess.run(
        ["adb", "-s", device, *args], capture_output=True, text=True, encoding="utf-8"
    ).stdout


def sample(device: str) -> dict:
    stamp = datetime.now(timezone.utc).isoformat()
    pid = adb(device, "shell", "pidof", "com.aegis.surveillance").strip()

    entry: dict = {"at": stamp, "pid": pid or None}

    if pid:
        meminfo = adb(device, "shell", f"dumpsys meminfo {pid}")
        for label, key in (("TOTAL PSS:", "pss_mb"), ("TOTAL RSS:", "rss_mb"),
                           ("Native Heap:", "native_mb")):
            match = re.search(rf"{re.escape(label)}\s+(\d+)", meminfo)
            entry[key] = round(int(match.group(1)) / 1024, 1) if match else None

    battery = adb(device, "shell", "dumpsys battery")
    level = re.search(r"level:\s+(\d+)", battery)
    temp = re.search(r"temperature:\s+(\d+)", battery)
    entry["battery"] = int(level.group(1)) if level else None
    entry["temp_c"] = round(int(temp.group(1)) / 10, 1) if temp else None

    # `-t N` limits lines, not time: on a busy device 8000 lines of unrelated chatter pushed the
    # segment records out of the window, so the monitor reported zero segments while the device was
    # recording normally. The whole buffer is read instead - it is a few megabytes at most, and it
    # is a ring, so the counts are what is currently held and the caller sums positive deltas.
    log = adb(device, "logcat", "-d")
    entry["finalized"] = len(re.findall(r"segment_finalized", log))
    entry["uploaded"] = len(re.findall(r"nas_recording_uploaded", log))
    entry["upload_failures"] = len(re.findall(r"nas_recording_upload_failed", log))
    entry["detection_failures"] = len(re.findall(r"detection_failed", log))
    entry["crashes"] = len(re.findall(r"FATAL EXCEPTION", log))

    # `df -m` is not available on every ROM, and the path Android reports differs by version, so a
    # missing value is recorded rather than treated as zero. The figure is the whole data partition,
    # which is what retention pressure actually tracks.
    storage = adb(device, "shell", "df -k /data 2>/dev/null | tail -1")
    fields = storage.split()
    entry["free_mb"] = (
        round(int(fields[3]) / 1024) if len(fields) >= 4 and fields[3].isdigit() else None
    )

    return entry


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", required=True)
    parser.add_argument("--hours", type=float, default=24.0)
    parser.add_argument("--interval", type=float, default=600.0, help="seconds between samples")
    parser.add_argument("--out", default="soak.jsonl")
    args = parser.parse_args()

    out = Path(args.out)
    deadline = time.time() + args.hours * 3600
    first_pss = None
    totals: dict = {"last": None}
    print(f"soaking {args.device} for {args.hours}h, sampling every {args.interval}s -> {out}")

    while time.time() < deadline:
        try:
            entry = sample(args.device)
        except Exception as error:  # keep the run alive across an adb hiccup
            entry = {"at": datetime.now(timezone.utc).isoformat(),
                     "error": f"{type(error).__name__}: {error}"}

        pss = entry.get("pss_mb")
        if first_pss is None and pss:
            first_pss = pss
        drift = round(pss - first_pss, 1) if (pss and first_pss) else None
        entry["pss_drift_mb"] = drift

        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

        # Accumulate positive deltas: a drop means the ring buffer rolled, not that work reversed.
        previous = totals["last"]
        for key in ("finalized", "uploaded", "upload_failures", "detection_failures", "crashes"):
            current = entry.get(key) or 0
            prior = (previous or {}).get(key) or 0
            if current >= prior:
                totals[key] = totals.get(key, 0) + (current - prior)
            else:
                # Rolled over; the current value is all we can still see.
                totals[key] = totals.get(key, 0) + current
        totals["last"] = entry
        entry["cumulative"] = {k: v for k, v in totals.items() if k not in ("last",)}

        print(f"  {entry['at']} pss={pss} drift={drift} battery={entry.get('battery')} "
              f"seg_total={entry['cumulative'].get('finalized', 0)} "
              f"up_total={entry['cumulative'].get('uploaded', 0)} "
              f"fail={entry['cumulative'].get('upload_failures', 0)} "
              f"crash={entry['cumulative'].get('crashes', 0)}", flush=True)

        time.sleep(args.interval)

    print("soak window complete")
    return 0


if __name__ == "__main__":
    sys.exit(main())