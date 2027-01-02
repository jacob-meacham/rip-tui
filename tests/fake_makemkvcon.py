#!/usr/bin/env python3
"""Stand-in for makemkvcon that behaves as MakeMKV 2.1.0 was observed to.

In particular it numbers titles after dropping those under --minlength, and
exits 0 even when a title could not be saved. Reads $FAKE_DISC, a JSON file:
{"name": str, "titles": [{"source", "seconds", "size", "fails"?}], "hang"?: str}
"""

import json
import os
import sys
import time
from pathlib import Path

DEFAULT_MIN_LENGTH = 120


def main() -> int:
    args = sys.argv[1:]
    min_length = DEFAULT_MIN_LENGTH
    positional = []
    for arg in args:
        if arg.startswith("--minlength="):
            min_length = int(arg.split("=")[1])
        elif not arg.startswith("-"):
            positional.append(arg)
    disc = json.loads(Path(os.environ["FAKE_DISC"]).read_text())
    titles = [t for t in disc["titles"] if t["seconds"] >= min_length]
    command = positional[0]

    print('MSG:1005,0,1,"MakeMKV v2.1.0 linux(x64-release) started","%1 started","x"')
    if disc.get("hang") == command:
        print('PRGC:5017,0,"Hanging"', flush=True)
        time.sleep(60)
    if command == "info":
        return info(disc, titles)
    if command == "backup":
        return backup(disc, Path(positional[2]))
    return mkv(disc, titles, int(positional[2]), Path(positional[3]))


def info(disc: dict, titles: list[dict]) -> int:
    if disc.get("unreadable"):
        print('MSG:5010,0,0,"Failed to open disc","Failed to open disc"')
        return 0
    print(f'CINFO:2,0,"{disc["name"]}"')
    for number, title in enumerate(titles):
        hours, rest = divmod(title["seconds"], 3600)
        duration = f"{hours}:{rest // 60:02d}:{rest % 60:02d}"
        attributes = {
            2: disc["name"],
            8: 5,
            9: duration,
            10: "1.0 GB",
            11: title["size"],
            16: title["source"],
            27: output_name(disc, number),
        }
        for code, value in attributes.items():
            print(f'TINFO:{number},{code},0,"{value}"')
    return 0


def backup(disc: dict, output: Path) -> int:
    stream = output / "BDMV" / "STREAM"
    stream.mkdir(parents=True, exist_ok=True)
    (stream / "00001.m2ts").write_bytes(b"x" * 100)
    print('PRGT:5024,0,"Backing up"\nPRGV:0,65536,65536')
    if disc.get("backup_fails"):
        print('MSG:5080,0,0,"Backup failed","Backup failed"')
    return 0


def mkv(disc: dict, titles: list[dict], number: int, output: Path) -> int:
    title = titles[number]
    path = output / output_name(disc, number)
    path.write_bytes(title["source"].encode().ljust(title["size"], b"\0"))
    print('PRGT:5024,0,"Saving all titles to MKV files"\nPRGV:65536,32768,65536')
    if title.get("fails"):
        print(f'MSG:5003,0,2,"Failed to save title {number} to file {path}","%1","x"')
    return 0


def output_name(disc: dict, number: int) -> str:
    return f"{disc['name']}_t{number:02d}.mkv"


if __name__ == "__main__":
    sys.exit(main())
