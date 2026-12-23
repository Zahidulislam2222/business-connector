"""Daily copies of the file store, and putting one back. Run by deploy/backup.sh and deploy/restore.sh.

    python -m server.filecopy save <live> <copies> <name>
    python -m server.filecopy put-back <live> <copies> <name>

Stored files never change after they are written, and they are encrypted already. So a new copy takes a file from
the copy before it (a hard link, no space) and reads only new ones from the live store. Needs no settings.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import time
from collections.abc import Iterator
from pathlib import Path

FILE = re.compile(r"[0-9a-f]{40}")
DAY = re.compile(r"\d{8}T\d{6}Z")
LOG = "removals.log"  # paperwork/leaving.py writes it
KEEP_DAYS = 13  # gone before they are 14 days old


def files(folder: Path) -> Iterator[Path]:
    for part in sorted(folder.glob("[0-9a-f][0-9a-f]")):
        yield from (path for path in sorted(part.iterdir()) if FILE.fullmatch(path.name))


def bring(source: Path, target: Path) -> None:
    """Under its own name only when it is whole."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(".part")
    shutil.copyfile(source, part)
    with open(part, "rb+") as out:
        os.fsync(out.fileno())
    part.replace(target)


def copies_in(folder: Path) -> list[Path]:
    return sorted(path for path in folder.iterdir() if DAY.fullmatch(path.name))


def save(live: Path, copies: Path, name: str) -> str:
    if not DAY.fullmatch(name):
        raise SystemExit("the name must be a time such as 20261221T211700Z")
    copies.mkdir(parents=True, exist_ok=True)
    for half in copies.glob("*.half"):
        shutil.rmtree(half)
    before = copies_in(copies)
    work, count, new = copies / f"{name}.half", 0, 0
    work.mkdir()
    for path in files(live):
        inside = path.relative_to(live)
        known = before[-1] / inside if before else None
        target = work / inside
        try:
            if known is not None and known.exists() and known.stat().st_size == path.stat().st_size:
                target.parent.mkdir(exist_ok=True)
                os.link(known, target)
            else:
                bring(path, target)
                new += 1
        except FileNotFoundError:
            continue  # it was removed while this ran
        count += 1
    if (live / LOG).exists():
        bring(live / LOG, work / LOG)
    work.replace(copies / name)
    limit = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() - KEEP_DAYS * 86400))
    for old in copies_in(copies):
        if old.name < limit and old.name != name:
            shutil.rmtree(old)
    return f"files ok {name} {count} files, {new} new"


def put_back(live: Path, copies: Path, name: str) -> str:
    """Only what is missing. The removal log of the live store stays when there is one, because it is newer than
    any copy. After the loss of the disk the newest copy of it comes back, also when older files are asked for."""
    logs = [copy / LOG for copy in copies_in(copies) if (copy / LOG).exists()] if copies.is_dir() else []
    if logs and not (live / LOG).exists():
        bring(logs[-1], live / LOG)
    folder = copies / name
    if not DAY.fullmatch(name) or not folder.is_dir():
        return f"there is no copy of the files with the name {name}; notes will say that a file is missing"
    count = 0
    for path in files(folder):
        target = live / path.relative_to(folder)
        if not target.exists():
            bring(path, target)
            count += 1
    return f"{count} files were put back"


def main() -> None:
    if len(sys.argv) != 5 or sys.argv[1] not in ("save", "put-back"):
        sys.exit(__doc__)
    work = save if sys.argv[1] == "save" else put_back
    print(work(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]))


if __name__ == "__main__":
    main()
