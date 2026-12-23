"""Install the official GitHub Lightpanda binary beside this Python executable.

Usage: venv/bin/python scripts/install_lightpanda.py [--version 1.0.10]
The download is verified against the SHA-256 digest published by GitHub.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import sys
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

REPO = "https://api.github.com/repos/lightpanda-io/browser/releases/"


def install(version: str, dest: Path) -> Path:
    system = {"Linux": "linux", "Darwin": "macos"}.get(platform.system())
    arch = {"x86_64": "x86_64", "AMD64": "x86_64", "arm64": "aarch64", "aarch64": "aarch64"}.get(platform.machine())
    if not system or not arch:
        raise ValueError("Lightpanda binaries support Linux/macOS on x86_64/aarch64; use WSL on Windows")
    if not re.fullmatch(r"[A-Za-z0-9._-]+", version):
        raise ValueError("Invalid release version")
    release = "latest" if version == "latest" else "tags/" + version
    headers = {"User-Agent": "betterosint-lightpanda-installer", "Accept": "application/vnd.github+json"}
    with urlopen(Request(REPO + release, headers=headers), timeout=30) as response:
        metadata = json.load(response)
    asset = next((a for a in metadata.get("assets", []) if a.get("name") == f"lightpanda-{arch}-{system}"), None)
    if not asset:
        raise ValueError("The release has no binary for this platform")
    digest = str(asset.get("digest") or "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("GitHub did not publish a SHA-256 digest for this binary")
    url = asset["browser_download_url"]
    if not url.startswith("https://github.com/lightpanda-io/browser/releases/download/"):
        raise ValueError("The release returned an unexpected download URL")
    dest.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent, prefix=".lightpanda-", delete=False) as output:
            temporary = Path(output.name)
            checksum = hashlib.sha256()
            size = 0
            with urlopen(Request(url, headers={"User-Agent": headers["User-Agent"]}), timeout=60) as response:
                while chunk := response.read(1024 * 1024):
                    size += len(chunk)
                    if size > 200 * 1024 * 1024:
                        raise ValueError("Binary download exceeds 200 MiB")
                    output.write(chunk)
                    checksum.update(chunk)
            output.flush()
            os.fsync(output.fileno())
        if size != asset.get("size") or "sha256:" + checksum.hexdigest() != digest:
            raise ValueError("Binary size or SHA-256 digest does not match the GitHub release")
        temporary.chmod(0o755)
        temporary.replace(dest)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    print(f"Installed Lightpanda {metadata['tag_name']} at {dest}")
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", default="1.0.10")
    parser.add_argument("--dest", type=Path, default=Path(sys.executable).with_name("lightpanda"))
    args = parser.parse_args()
    try:
        install(args.version, args.dest)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Lightpanda installation failed: {error}\n")
