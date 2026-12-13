#!/usr/bin/env python3
"""Measures the runtime cost of a device running Aegis.

The benchmark exists because every claim about performance so far was anecdotal: one 55 ms
inference sample and a segment size. Numbers taken once cannot distinguish a steady state from a
leak, so this samples over a window and reports the trend, not just the mean.

It never restarts the app. That matters more than it sounds: an adb-driven `am` command that force
stops the package also ends the recording, so a careless benchmark destroys what it is measuring.

Usage:
    python perf-baseline.py --device 192.168.110.7:37005 --minutes 5 --out baseline.json
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
import time


def adb(device: str, *args: str) -> str:
    result = subprocess.run(
        ["adb", "-s", device, *args], capture_output=True, text=True, encoding="utf-8"
    )
    return result.stdout


def app_pid(device: str) -> str | None:
    out = adb(device, "shell", "pidof", "com.aegis.surveillance").strip()
    return out or None


def memory(device: str, pid: str) -> dict | None:
    out = adb(device, "shell", f"dumpsys meminfo {pid}")
    pss = re.search(r"TOTAL PSS:\s+(\d+)", out)
    rss = re.search(r"TOTAL RSS:\s+(\d+)", out)
    native = re.search(r"Native Heap:\s+(\d+)", out)
    if not pss:
        return None
    return {
        "pss_mb": int(pss.group(1)) / 1024,
        "rss_mb": int(rss.group(1)) / 1024 if rss else None,
        "native_mb": int(native.group(1)) / 1024 if native else None,
    }


def battery(device: str) -> dict:
    out = adb(device, "shell", "dumpsys battery")
    level = re.search(r"level:\s+(\d+)", out)
    temp = re.search(r"temperature:\s+(\d+)", out)
    return {
        "level": int(level.group(1)) if level else None,
        # dumpsys reports tenths of a degree.
        "temp_c": int(temp.group(1)) / 10 if temp else None,
    }


def segments(device: str) -> int:
    """Segments finalised so far, counted from logcat since the window began."""
    out = adb(device, "logcat", "-d")
    return len(re.findall(r"segment_finalized", out))


def inference_samples(device: str) -> list[int]:
    out = adb(device, "logcat", "-d")
    return [int(m) for m in re.findall(r"debug_detection .*elapsed_ms=(\d+)", out)]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--device", required=True)
    parser.add_argument("--minutes", type=float, default=5.0)
    parser.add_argument("--interval", type=float, default=30.0)
    parser.add_argument("--out", default="perf-baseline.json")
    args = parser.parse_args()

    pid = app_pid(args.device)
    if not pid:
        print("FAIL: Aegis is not running on the device; start it first.", file=sys.stderr)
        return 1
    print(f"aegis pid={pid}")

    samples = []
    start_battery = battery(args.device)
    print(f"start: battery {start_battery['level']}% {start_battery['temp_c']}C")

    # Clear logcat once at the start so counts reflect this window only.
    adb(args.device, "logcat", "-c")

    deadline = time.time() + args.minutes * 60
    while time.time() < deadline:
        mem = memory(args.device, pid)
        bat = battery(args.device)
        if mem:
            samples.append({"t": round(time.time() - (deadline - args.minutes * 60), 1), **mem, **bat})
            print(f"  pss={mem['pss_mb']:.1f}MB rss={mem['rss_mb']:.1f}MB "
                  f"native={mem['native_mb']:.1f}MB battery={bat['level']}% {bat['temp_c']}C")
        time.sleep(args.interval)

    end = memory(args.device, pid) or samples[-1]
    final_battery = battery(args.device)

    pss_values = [s["pss_mb"] for s in samples]
    report = {
        "device": args.device,
        "window_minutes": args.minutes,
        "samples": len(samples),
        "pss_mb": {
            "first": pss_values[0] if pss_values else None,
            "last": pss_values[-1] if pss_values else None,
            "min": min(pss_values) if pss_values else None,
            "max": max(pss_values) if pss_values else None,
            "median": statistics.median(pss_values) if pss_values else None,
            "growth_mb": round(pss_values[-1] - pss_values[0], 1) if len(pss_values) > 1 else 0,
        },
        "segments_finalised": segments(args.device),
        "inference_ms": inference_samples(args.device),
        "battery": {
            "start": start_battery,
            "end": final_battery,
            "drop_percent": (start_battery["level"] - final_battery["level"])
            if start_battery["level"] is not None and final_battery["level"] is not None else None,
            "temp_delta_c": round(final_battery["temp_c"] - start_battery["temp_c"], 1)
            if start_battery["temp_c"] is not None and final_battery["temp_c"] is not None else None,
        },
        "raw": samples,
    }

    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)

    print()
    print(f"segments in window: {report['segments_finalised']}")
    print(f"pss median {report['pss_mb']['median']:.1f} MB, growth {report['pss_mb']['growth_mb']} MB")
    print(f"battery {start_battery['level']}% -> {final_battery['level']}% "
          f"over {args.minutes} min, temp delta {report['battery']['temp_delta_c']}C")
    if report["inference_ms"]:
        times = report["inference_ms"]
        print(f"inference: n={len(times)} median={statistics.median(times)}ms max={max(times)}ms")
    print(f"written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())