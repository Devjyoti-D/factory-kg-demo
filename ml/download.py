"""Download the public benchmark datasets used by the anomaly-detection study.

    python -m ml.download            # everything (about 1.5 GB)
    python -m ml.download --small    # skip the two large Rieth "Faulty" files

Every file gets a SHA-256 checksum written to data/raw/MANIFEST.json. The
checksums are later stored in the knowledge graph as provenance for the
model-derived KPIs, so you can prove which exact file a number came from.

Datasets (none are redistributed in this repository):
  * Tennessee Eastman Process, original Braatz set (Chiang, Russell & Braatz 2000)
    https://github.com/camaramm/tennessee-eastman-profBraatz
  * Tennessee Eastman Process, extended Rieth et al. (2017) set, Harvard Dataverse
    doi:10.7910/DVN/6C3JR1
  * SKAB - Skoltech Anomaly Benchmark (Katser & Kozitsin 2020), real sensors
    from a water-circulation test rig. https://github.com/waico/SKAB (GPL-3.0)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

RAW = Path(__file__).resolve().parents[1] / "data" / "raw"

BRAATZ = "https://raw.githubusercontent.com/camaramm/tennessee-eastman-profBraatz/master/"
DATAVERSE = "https://dataverse.harvard.edu/api/access/datafile/"
SKAB = "https://raw.githubusercontent.com/waico/SKAB/master/data/"

RIETH = {  # Dataverse file id -> name
    3031241: "TEP_FaultFree_Training.RData",
    3031240: "TEP_FaultFree_Testing.RData",
    3031242: "TEP_Faulty_Training.RData",
    3031243: "TEP_Faulty_Testing.RData",
}
SKAB_FILES = (["anomaly-free/anomaly-free.csv"]
              + [f"valve1/{i}.csv" for i in range(16)]
              + [f"valve2/{i}.csv" for i in range(4)]
              + [f"other/{i}.csv" for i in range(1, 15)])


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(url: str, dest: Path, retries: int = 3) -> bool:
    if dest.exists() and dest.stat().st_size > 0:
        return True
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "factory-kg-demo/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r, tmp.open("wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            tmp.replace(dest)
            return True
        except Exception as e:  # network hiccups: retry, then report
            if getattr(e, "code", None) == 404:
                return False
            print(f"  retry {attempt}/{retries} for {url}: {e}", file=sys.stderr)
            time.sleep(3 * attempt)
    return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--small", action="store_true", help="skip the large Rieth faulty files")
    args = ap.parse_args()

    jobs: list[tuple[str, Path, str]] = []
    for i in range(22):
        for suffix in ("", "_te"):
            name = f"d{i:02d}{suffix}.dat"
            jobs.append((BRAATZ + name, RAW / "tep_braatz" / name, "TEP (Braatz)"))
    for fid, name in RIETH.items():
        if args.small and "Faulty" in name:
            continue
        jobs.append((f"{DATAVERSE}{fid}", RAW / "tep_rieth" / name, "TEP (Rieth 2017)"))
    for rel in SKAB_FILES:
        jobs.append((SKAB + rel, RAW / "skab" / rel, "SKAB"))

    manifest = {}
    for url, dest, source in jobs:
        ok = fetch(url, dest)
        rel = dest.relative_to(RAW).as_posix()
        if not ok:
            print(f"  missing: {rel}")
            continue
        manifest[rel] = {"source": source, "url": url, "bytes": dest.stat().st_size,
                         "sha256": sha256(dest)}
        print(f"  ok  {rel}  {dest.stat().st_size/1e6:.1f} MB")

    (RAW / "MANIFEST.json").write_text(json.dumps(manifest, indent=1))
    print(f"{len(manifest)} files, manifest at {RAW / 'MANIFEST.json'}")


if __name__ == "__main__":
    main()
