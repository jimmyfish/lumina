#!/usr/bin/env python3
"""Sync reports/ directories with reports.json."""

import json
import os

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reports")

manifest = sorted(
    [d for d in os.listdir(BASE)
     if os.path.isdir(os.path.join(BASE, d)) and d != "_viewer"],
    reverse=True,
)

out = os.path.join(BASE, "reports.json")
with open(out, "w") as f:
    json.dump(manifest, f)

print(f"Synced {len(manifest)} reports -> {out}")
