"""Extract only the 8-bit RGB GeoTIFFs from the SpaceNet-5 Mumbai archive.

The archive is one 20 GB gzip stream, so it can only be read front to back. This makes a
single pass, writes nothing but the PS-RGB tiles, and is safe to re-run: tiles already on
disk are kept. It stops as soon as the RGB folder has been passed.

    python scripts/extract_imagery.py --archive <tar.gz> --out <dir>
"""
import argparse
import io
import json
import os
import re
import shutil
import sys
import tarfile
import time
from pathlib import Path

NAME = re.compile(r"^SN5_roads_train_AOI_8_Mumbai_PS-RGB_chip(\d+)\.tif$")


class RetryingReader(io.RawIOBase):
    """Sequential reader that survives transient errors on cloud-synced drives."""

    def __init__(self, path):
        self.path, self.pos = path, 0
        self.size = os.path.getsize(path)
        self.f = open(path, "rb", buffering=0)

    def readable(self):
        return True

    def readinto(self, buf):
        for attempt in range(12):
            try:
                n = self.f.readinto(buf)
                self.pos += n
                return n
            except OSError as exc:
                print(f"read error at {self.pos}: {exc}; retry {attempt + 1}", flush=True)
                time.sleep(min(60, 2 ** attempt))
                try:
                    self.f.close()
                    self.f = open(self.path, "rb", buffering=0)
                    self.f.seek(self.pos)
                except OSError:
                    pass
        raise OSError(f"giving up reading archive at byte {self.pos}")


def write_status(out, **kw):
    tmp = out / "extract_status.json.tmp"
    tmp.write_text(json.dumps(kw))
    os.replace(tmp, out / "extract_status.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--archive", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--min-free-gb", type=float, default=4.0)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    raw = RetryingReader(a.archive)
    saved = seen = 0
    in_rgb = False
    t0 = last = time.time()
    # Large buffer keeps the number of round trips to a network drive low.
    with tarfile.open(fileobj=io.BufferedReader(raw, 8 << 20), mode="r|gz", bufsize=1 << 20) as tar:
        for m in tar:
            base = m.name.rsplit("/", 1)[-1]
            hit = m.isfile() and NAME.match(base)
            if hit:
                in_rgb = True
                seen += 1
                dest = out / base
                if not (dest.exists() and dest.stat().st_size == m.size):
                    if shutil.disk_usage(out).free < a.min_free_gb * 1e9 + m.size:
                        write_status(out, state="disk_full", saved=saved, seen=seen)
                        sys.exit(f"Stopped: less than {a.min_free_gb} GB free on the output drive")
                    tmp = dest.with_suffix(".part")
                    with tar.extractfile(m) as src, open(tmp, "wb") as dst:
                        shutil.copyfileobj(src, dst, 1 << 20)
                    os.replace(tmp, dest)
                    saved += 1
            elif in_rgb and m.isfile():
                break  # passed the end of the RGB folder
            now = time.time()
            if now - last > 15:
                last = now
                free = shutil.disk_usage(out).free / 1e9
                write_status(out, state="running", read=raw.pos, total=raw.size, seen=seen,
                             saved=saved, current=m.name.rsplit("/", 2)[-2:], free_gb=round(free, 1))
                print(f"{raw.pos / raw.size:6.1%} {raw.pos / 1e6 / (now - t0):5.1f} MB/s rgb={seen} "
                      f"free={free:.1f}GB {base}", flush=True)
    write_status(out, state="complete", seen=seen, saved=saved)
    print(f"Done: {seen} RGB tiles in archive, {saved} newly written, {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
