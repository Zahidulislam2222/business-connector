"""Daily copies of the stored files, and putting them back."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from checks import check

from server.filecopy import put_back, save

A, B, C = "a" * 40, "b" * 40, "c" * 40


def put(folder: Path, name: str, text: str) -> Path:
    path = folder / name[:2] / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def day(ago: float) -> str:
    return time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(time.time() - ago * 86400))


def test_copies_take_no_extra_space_and_expire(tmp_path: Path) -> None:
    live, copies = tmp_path / "live", tmp_path / "copies"
    put(live, A, "one")
    (live / "removals.log").write_text("x", encoding="utf-8")
    put(live, "ab.part", "half")
    save(live, copies, first := day(13.5))
    gone = put(live, B, "two")
    save(live, copies, second := day(5))
    gone.unlink()  # removed by its owner
    put(live, C, "three")
    check(save(live, copies, third := day(0)) == f"files ok {third} 2 files, 1 new")
    check(sorted(path.name for path in copies.iterdir()) == [second, third], first)
    check(os.stat(copies / second / "aa" / A).st_nlink == 2)
    check(not (copies / third / "bb" / B).exists() and (copies / second / "bb" / B).exists())


def test_a_copy_that_stopped_half_way_does_not_count(tmp_path: Path) -> None:
    live, copies = tmp_path / "live", tmp_path / "copies"
    put(live, A, "one")
    (copies / f"{day(1)}.half" / "aa").mkdir(parents=True)
    save(live, copies, name := day(0))
    check([path.name for path in copies.iterdir()] == [name])


def test_putting_back_brings_only_what_is_missing(tmp_path: Path) -> None:
    live, copies = tmp_path / "live", tmp_path / "copies"
    lost = put(live, A, "one")
    put(live, B, "two")
    (live / "removals.log").write_text("older", encoding="utf-8")
    save(live, copies, name := day(0))
    lost.unlink()
    (live / "removals.log").write_text("newer", encoding="utf-8")
    check(put_back(live, copies, name) == "1 files were put back")
    check(lost.read_text(encoding="utf-8") == "one")
    check((live / "removals.log").read_text(encoding="utf-8") == "newer")
    (live / "removals.log").unlink()
    put_back(live, copies, name)  # the disk was lost: later removals must still be known
    check((live / "removals.log").read_text(encoding="utf-8") == "older")
    check("no copy" in put_back(live, copies, "../../etc"))
    with pytest.raises(SystemExit):
        save(live, copies, "today")
