"""Download the Chinook sample database (1 MB) into data/.

    python scripts/get_sample_data.py

The version and checksum are pinned, because the eval's expected answers
depend on the exact contents.
"""

import hashlib
import sys
import urllib.request
from pathlib import Path

URL = "https://github.com/lerocha/chinook-database/releases/download/v1.4.5/Chinook_Sqlite.sqlite"
SHA256 = "bdf635be69850bd3be09c9a2dbeef7ddfb80036bd3ef3381383cd03b61e4a61a"
DEST = Path(__file__).resolve().parent.parent / "data" / "Chinook_Sqlite.sqlite"


def main():
    if DEST.exists():
        if hashlib.sha256(DEST.read_bytes()).hexdigest() == SHA256:
            print(f"Already installed: {DEST}")
            return 0
        print(f"{DEST} exists but isn't the expected version. Move it away and run this again.")
        return 1

    print(f"Downloading {URL}")
    with urllib.request.urlopen(URL, timeout=60) as response:
        content = response.read()
    if hashlib.sha256(content).hexdigest() != SHA256:
        print("The download doesn't match the expected checksum. Nothing was saved.")
        return 1

    DEST.parent.mkdir(parents=True, exist_ok=True)
    partial = DEST.with_suffix(".partial")
    partial.write_bytes(content)
    partial.replace(DEST)
    print(f"Saved {DEST}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
