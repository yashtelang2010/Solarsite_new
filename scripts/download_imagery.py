"""Download the Mumbai RGB GeoTIFFs (about 5 GB) from SpaceNet's public bucket.

These are the same PS-RGB files that are inside SN5_roads_train_AOI_8_Mumbai.tar.gz, without the
other 15 GB. Free, no account needed. Safe to re-run: complete files are skipped. Each file is
checked against the MD5 published by the bucket.

    python scripts/download_imagery.py --out <dir>
"""
import argparse
import hashlib
import os
import re
import shutil
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

BASE = "https://spacenet-dataset.s3.amazonaws.com/"
PREFIX = "spacenet/SN5_roads/train/AOI_8_Mumbai/PS-RGB/"
NAME = re.compile(r"^SN5_roads_train_AOI_8_Mumbai_PS-RGB_chip\d+\.tif$")
NS = {"s": "http://s3.amazonaws.com/doc/2006-03-01/"}


def listing(client):
    token, files = None, []
    while True:
        params = {"list-type": "2", "prefix": PREFIX}
        if token:
            params["continuation-token"] = token
        r = client.get(BASE, params=params)
        r.raise_for_status()
        root = ET.fromstring(r.content)
        for c in root.findall("s:Contents", NS):
            key = c.findtext("s:Key", namespaces=NS)
            name = key.rsplit("/", 1)[-1]
            if NAME.match(name):
                files.append((key, name, int(c.findtext("s:Size", namespaces=NS)),
                              c.findtext("s:ETag", namespaces=NS).strip('"')))
        token = root.findtext("s:NextContinuationToken", namespaces=NS)
        if not token:
            return files


def fetch(client, out, key, name, size, etag):
    dest = out / name
    if dest.exists() and dest.stat().st_size == size:
        return 0
    for attempt in range(6):
        try:
            r = client.get(BASE + key)
            r.raise_for_status()
            if len(r.content) != size:
                raise ValueError("short read")
            if "-" not in etag and hashlib.md5(r.content).hexdigest() != etag:
                raise ValueError("checksum mismatch")
            tmp = dest.with_suffix(".part")
            tmp.write_bytes(r.content)
            os.replace(tmp, dest)
            return size
        except (httpx.HTTPError, ValueError) as exc:
            err = exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f"{name}: {err!r}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--workers", type=int, default=12)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=120, limits=httpx.Limits(max_connections=a.workers)) as client:
        files = listing(client)
        todo = sum(f[2] for f in files if not (out / f[1]).exists())
        print(f"{len(files)} tiles listed, {todo / 1e9:.2f} GB to download", flush=True)
        if shutil.disk_usage(out).free < todo + 3e9:
            sys.exit("Not enough free disk space.")
        t0, got, done, failed = time.time(), 0, 0, []
        with ThreadPoolExecutor(a.workers) as ex:
            for f in as_completed([ex.submit(fetch, client, out, *f) for f in files]):
                try:
                    got += f.result()
                except RuntimeError as exc:
                    failed.append(str(exc))
                done += 1
                if done % 50 == 0 or done == len(files):
                    print(f"{done}/{len(files)}  {got / 1e6 / (time.time() - t0):.1f} MB/s", flush=True)
    if failed:
        sys.exit("Failed (run again to retry):\n" + "\n".join(failed))
    print("Complete.")


if __name__ == "__main__":
    main()
