#!/usr/bin/env python3
"""Fetch the breezeai-cog parser wheel for this machine, resumably, and print its local path. Stdlib only.

Why: `uvx … breezeai-cog@latest` downloads a ~35 MB wheel from GitHub's release host and gives up when the link is slow
(each read times out after ~30 s, and every retry starts from byte 0). On a throttled network (Dec 2026: ~20 KB/s) it
never finishes. This script downloads with HTTP Range resume, so a stall only costs a reconnect, checks the sha256 the
package index publishes, and keeps the wheel in a cache so later runs need no network at all.

  cog_wheel.py [--index URL] [--cache DIR] [--attempts N] [--offline]
    prints one JSON line: {"wheel": "<path>", "version": "...", "source": "cache|download|cache (index unreachable)"}
    exit 1 with {"error": ...} when no wheel could be had.

Then run the parser from the file (no index, no download):
  uvx --python 3.12 --from "<wheel>" breezeai-cog <command> …
"""
import argparse
import glob
import hashlib
import json
import os
import platform
import re
import sys
import time
import urllib.error
import urllib.request

INDEX = "https://accionlabs.github.io/breezeai-cog-releases/simple/breezeai-cog/"
CACHE = os.path.join(os.path.expanduser("~"), ".cache", "breeze", "cog")
CHUNK = 1 << 16


def platform_tag() -> str:
    system, machine = platform.system().lower(), platform.machine().lower()
    arm = machine in ("arm64", "aarch64")
    if system == "windows":
        return "win_amd64"
    if system == "darwin":
        return "macosx_11_0_arm64" if arm else "macosx_11_0_x86_64"
    return "manylinux_2_17_aarch64" if arm else "manylinux_2_17_x86_64"


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def version_of(name: str) -> tuple:
    m = re.match(r"breezeai_cog-([0-9.]+)-", os.path.basename(name))
    return tuple(int(x) for x in m.group(1).split(".")) if m else ()


def newest_cached(cache: str, tag: str) -> str:
    wheels = sorted(glob.glob(os.path.join(cache, f"breezeai_cog-*-{tag}.whl")), key=version_of)
    return wheels[-1] if wheels else ""


def read_index(url: str) -> list[tuple[str, str, str]]:
    """(file name, download url, sha256) for every wheel the index lists."""
    html = urllib.request.urlopen(url, timeout=60).read().decode("utf-8", "replace")
    out = []
    for href in re.findall(r'href="([^"]+)"', html):
        link, _, frag = href.partition("#sha256=")
        name = link.rsplit("/", 1)[-1]
        if name.endswith(".whl") and frag:
            out.append((name, link, frag))
    return out


def download(url: str, dest: str, attempts: int) -> None:
    part = dest + ".part"
    for attempt in range(1, attempts + 1):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        req = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                if have and resp.status != 206:      # the server ignored the range: start over
                    have = 0
                with open(part, "ab" if have else "wb") as f:
                    for block in iter(lambda: resp.read(CHUNK), b""):
                        f.write(block)
            os.replace(part, dest)
            return
        except urllib.error.HTTPError as e:
            if e.code == 416:                        # already complete
                os.replace(part, dest)
                return
            err = f"HTTP {e.code}"
        except Exception as e:  # noqa: BLE001 — stalls and resets are what the resume is for
            err = type(e).__name__
        got = os.path.getsize(part) if os.path.exists(part) else 0
        print(f"attempt {attempt}/{attempts}: {err}, {got} bytes so far; resuming", file=sys.stderr)
        time.sleep(min(30, 2 * attempt))
    raise RuntimeError(f"download did not finish after {attempts} attempts")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--index", default=INDEX)
    ap.add_argument("--cache", default=CACHE)
    ap.add_argument("--attempts", type=int, default=40)
    ap.add_argument("--offline", action="store_true", help="use the newest cached wheel; no network")
    a = ap.parse_args()
    os.makedirs(a.cache, exist_ok=True)
    tag = platform_tag()

    def done(path, source):
        print(json.dumps({"wheel": path, "version": ".".join(map(str, version_of(path))), "source": source}))
        sys.exit(0)

    if a.offline:
        cached = newest_cached(a.cache, tag)
        if cached:
            done(cached, "cache")
        print(json.dumps({"error": f"no cached wheel for {tag} in {a.cache}"}))
        sys.exit(1)
    try:
        wheels = [w for w in read_index(a.index) if w[0].endswith(f"-cp312-cp312-{tag}.whl")]
    except Exception as e:  # noqa: BLE001
        cached = newest_cached(a.cache, tag)
        if cached:
            done(cached, "cache (index unreachable)")
        print(json.dumps({"error": f"index unreachable ({type(e).__name__}) and no cached wheel for {tag}"}))
        sys.exit(1)
    if not wheels:
        print(json.dumps({"error": f"the index lists no wheel for {tag}"}))
        sys.exit(1)
    name, url, digest = max(wheels, key=lambda w: version_of(w[0]))
    dest = os.path.join(a.cache, name)
    if os.path.exists(dest) and sha256(dest) == digest:
        done(dest, "cache")
    try:
        download(url, dest, a.attempts)
    except RuntimeError as e:
        print(json.dumps({"error": str(e), "partial": dest + ".part"}))
        sys.exit(1)
    if sha256(dest) != digest:
        os.remove(dest)
        print(json.dumps({"error": "sha256 mismatch: the download was removed; run again"}))
        sys.exit(1)
    done(dest, "download")


if __name__ == "__main__":
    main()
