# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fetch the pinned upstream archive, or use a byte-identical local copy."""
import hashlib
from http.client import HTTPException
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

VERSION = "v0.1.1"
RELEASE = f"https://github.com/BeiChenStanly/Terracotta-server/releases/download/{VERSION}"
TARGETS = {
    "amd64": ("x86_64", "712612df0929d7ec607362ac1ec42c04f6218d546522b26deb5ccdb36a02f494"),
    "arm64": ("aarch64", "59d88a9db66f7526d96c972a7246819a0a7bdd946f7d8a1cd9b5032cc80c350c"),
}
MAX_ARCHIVE = 32 * 1024 * 1024


def download(name):
    request = Request(f"{RELEASE}/{name}", headers={
        "User-Agent": "terracotta-hmcl-docker/2.1",
        "Accept": "application/octet-stream",
    })
    for attempt in range(3):
        try:
            with urlopen(request, timeout=60) as src:
                if not src.geturl().startswith("https://"):
                    raise ValueError("Unexpected download protocol")
                return src.read(MAX_ARCHIVE + 1)
        except (OSError, HTTPException) as exc:
            if isinstance(exc, HTTPError) and exc.code < 500 and exc.code not in (408, 429):
                raise
            if attempt == 2:
                raise
            print("Download interrupted. Retrying...", flush=True)
            time.sleep(2 ** attempt)


def get_binary(arch, directory):
    if arch not in TARGETS:
        raise ValueError("Only linux/amd64 and linux/arm64 are supported")
    suffix, expected = TARGETS[arch]
    name = f"terracotta-server-linux-{suffix}.tar.gz"
    local = Path(directory) / name
    if local.is_file():
        print(f"Using local {name}")
        with local.open("rb") as src:
            archive = src.read(MAX_ARCHIVE + 1)
    else:
        print(f"Downloading {VERSION}/{name}", flush=True)
        archive = download(name)
    if hashlib.sha256(archive).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch for {name}. Check the download or local copy")
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as bundle:
        member = bundle.getmember("./terracotta-server")
        if not member.isfile() or not 0 < member.size <= 64 * 1024 * 1024:
            raise ValueError("Unexpected executable in release archive")
        with bundle.extractfile(member) as src:
            return src.read()


def main():
    arch = subprocess.check_output(["dpkg", "--print-architecture"], text=True).strip()
    folder = Path(__file__).resolve().parent
    try:
        data = get_binary(arch, folder)
    except (OSError, HTTPException, KeyError, ValueError, tarfile.TarError) as exc:
        sys.exit(f"Terracotta-server: {exc}. See the offline build steps in README.md")
    output = folder / "terracotta-server"
    output.write_bytes(data)
    output.chmod(0o555)


if __name__ == "__main__":
    main()
