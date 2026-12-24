#!/usr/bin/env python3
"""Fingerprint a completed CivChat simulation run for cross-machine comparison.

Reads the run directory, the advance stdout log and the status JSON, and
writes a single results JSON with content hashes and headline values.
Used identically on GitHub Actions and on the local machine so the two
results can be compared field by field.

Generalized from the 2026-12-16 Actions trial script
(sim_trial_fingerprint.py). An optional --meta JSON file (run conditions
recorded by the caller) is embedded under the "meta" key.
"""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def dir_stats(root):
    total = 0
    count = 0
    for base, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(base, name)
            try:
                total += os.path.getsize(p)
                count += 1
            except OSError:
                pass
    return count, total


def chunk_listing(run_dir):
    """Listing of the chunks directory whose hash covers content.

    Each entry contributes its relative path and the sha256 of its
    bytes, so a chunk whose content changed while its name and size
    stayed the same changes listing_sha256 too (review 116: hashing
    the path strings alone could not detect that).
    """
    chunks_dir = os.path.join(run_dir, "chunks")
    rels = []
    total = 0
    if os.path.isdir(chunks_dir):
        for base, _dirs, files in os.walk(chunks_dir):
            for name in files:
                p = os.path.join(base, name)
                rels.append(os.path.relpath(p, chunks_dir))
                total += os.path.getsize(p)
    rels.sort()
    h = hashlib.sha256()
    for rel in rels:
        h.update(rel.encode())
        h.update(b"\0")
        h.update(sha256_file(os.path.join(chunks_dir, rel)).encode())
        h.update(b"\n")
    return {"count": len(rels), "total_bytes": total,
            "listing_sha256": h.hexdigest()}


def final_checkpoint_name(run_dir):
    """The run's finalized checkpoint, from LATEST when present.

    LATEST is written when a season is committed; a season directory
    left behind by an interrupted write is not finalized and must
    not become the fingerprint target just because its name sorts
    last (review 115). Without LATEST, fall back to the last season
    directory in sorted order.
    """
    latest = os.path.join(run_dir, "LATEST")
    if os.path.isfile(latest):
        with open(latest) as f:
            name = f.read().strip()
        if name:
            return name
    seasons = sorted(
        d for d in os.listdir(run_dir)
        if d.startswith("season-") and os.path.isdir(os.path.join(run_dir, d))
    )
    return seasons[-1] if seasons else None


def world_digest(run_dir, checkpoint):
    """Normalized digest of the final world, record-layer keys removed.

    Two runs whose record-layer composition differs (one records
    history, the other does not) cannot be compared by file hashes:
    the record layer legitimately changes the stored bytes without
    changing the simulated world. The digest is taken over the stored
    final world minus every record layer's RECORD_KEYS (the
    history_base contract: recording changes nothing outside those
    keys), using the same canonical JSON recipe as run_compare.digest,
    so chain verification can require equality when the record layers
    differ. Imports are lazy: the default fingerprint stays file-only.
    """
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    import engine
    import econ_records
    import history_base
    import world_records
    raw = engine.load(os.path.join(run_dir, checkpoint, "world.json"))
    excluded = (set(history_base.RECORD_KEYS)
                | set(econ_records.RECORD_KEYS)
                | set(world_records.RECORD_KEYS))
    slim = {k: v for k, v in raw.items() if k not in excluded}
    canonical = json.dumps(slim, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def runner_info():
    info = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
    }
    try:
        import numpy
        info["numpy"] = numpy.__version__
    except Exception:
        info["numpy"] = None
    try:
        with open("/proc/cpuinfo") as f:
            for line in f:
                if line.startswith("model name"):
                    info["cpu_model"] = line.split(":", 1)[1].strip()
                    break
    except OSError:
        pass
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal"):
                    info["mem_total_kb"] = int(line.split()[1])
                    break
    except OSError:
        pass
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", required=True, choices=["actions", "local"])
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--stdout", required=True)
    ap.add_argument("--status", required=True)
    ap.add_argument("--wall-file", default=None)
    ap.add_argument("--measure", default=None,
                    help="optional JSON record written by run_measured.py "
                         "(wall time and peak RSS of the sim step)")
    ap.add_argument("--sim-outcome", default=None)
    ap.add_argument("--upload-outcome", default=None)
    ap.add_argument("--world-digest", action="store_true",
                    help="also record world_digest: the normalized digest "
                         "of the final world with record-layer keys "
                         "removed (see world_digest())")
    ap.add_argument("--meta", default=None,
                    help="optional JSON file with run conditions to embed")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    result = {"kind": args.kind, "runner": runner_info()}
    if args.meta and os.path.exists(args.meta):
        try:
            with open(args.meta) as f:
                result["meta"] = json.load(f)
        except Exception:
            result["meta"] = None
    try:
        result["commit"] = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        result["commit"] = None

    if args.wall_file and os.path.exists(args.wall_file):
        with open(args.wall_file) as f:
            result["advance_wall_seconds"] = int(f.read().strip())

    if args.measure and os.path.exists(args.measure):
        try:
            with open(args.measure) as f:
                measure = json.load(f)
            result["measurement"] = {
                "wall_seconds": measure.get("wall_seconds"),
                "peak_rss_bytes": measure.get("peak_rss_bytes"),
                "peak_rss_mb": measure.get("peak_rss_mb"),
                "child_ru_maxrss_kb": measure.get("child_ru_maxrss_kb"),
                "exit_code": measure.get("exit_code"),
            }
        except Exception:
            result["measurement"] = None

    if os.path.exists(args.stdout):
        result["stdout_sha256"] = sha256_file(args.stdout)
        with open(args.stdout, "rb") as f:
            result["stdout_lines"] = sum(1 for _ in f)
    else:
        result["stdout_sha256"] = None

    status = {}
    if os.path.exists(args.status):
        try:
            with open(args.status) as f:
                status = json.load(f)
        except Exception:
            status = {}
    for key in ("run", "rules_directory"):
        status.pop(key, None)
    result["status"] = status

    seasons = sorted(
        d for d in os.listdir(args.run_dir)
        if d.startswith("season-") and os.path.isdir(os.path.join(args.run_dir, d))
    )
    result["final_checkpoint"] = final_checkpoint_name(args.run_dir)
    result["checkpoint_count"] = len(seasons)
    result["world_digest"] = (world_digest(args.run_dir,
                                           result["final_checkpoint"])
                              if args.world_digest
                              and result["final_checkpoint"]
                              and os.path.isdir(os.path.join(
                                  args.run_dir,
                                  result["final_checkpoint"])) else None)
    result["chunks"] = chunk_listing(args.run_dir)

    events_db = os.path.join(args.run_dir, "events.sqlite")
    if os.path.exists(events_db):
        result["events_sqlite"] = {
            "bytes": os.path.getsize(events_db),
            "sha256": sha256_file(events_db),
        }
    else:
        result["events_sqlite"] = None

    n_files, total_bytes = dir_stats(args.run_dir)
    result["run_file_count"] = n_files
    result["run_total_bytes"] = total_bytes

    steps = {}
    if args.sim_outcome is not None:
        steps["sim"] = args.sim_outcome
    if args.upload_outcome is not None:
        steps["upload"] = args.upload_outcome
    if steps:
        result["steps"] = steps

    with open(args.out, "w") as f:
        json.dump(result, f, indent=2, sort_keys=True)
    print(json.dumps({"wrote": args.out, "final_checkpoint": result["final_checkpoint"]}))


if __name__ == "__main__":
    main()
