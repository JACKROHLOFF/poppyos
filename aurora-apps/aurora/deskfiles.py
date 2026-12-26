"""Where desktop icons sit, and the file work behind them.

No GTK here, so the build can check it (tests/check_icons.py).

A position is (column, row) in grid cells: column 0 is the right-hand edge,
as on macOS, and row 0 is under the menu bar. Cells rather than pixels, so an
arrangement survives a change of icon size or screen.
"""

import itertools
import math
import os
import shutil
from pathlib import Path

# Endings that belong together: "photos.tar.gz" copies to "photos copy.tar.gz".
DOUBLE_SUFFIXES = (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")


def _occupy(free, spot):
    # A fractional icon overlaps at most four integer grid positions.
    x, y = spot
    for c in (math.floor(x), math.ceil(x)):
        for r in (math.floor(y), math.ceil(y)):
            free.pop((c, r), None)


def _nearest(free, want):
    return min(free, key=lambda p: (p[0] - want[0]) ** 2 + (p[1] - want[1]) ** 2, default=None)


def arrange(names, saved, cols, rows, snap):
    """{name: (column, row)} for every name.

    Those with a saved position go there first (the nearest free cell when
    snapping), then new ones fill the free cells from the top right down.
    Saved positions off this screen are pulled onto it.
    """
    free = dict.fromkeys(itertools.product(range(cols), range(rows)))
    placed = {}
    for name in names:
        if name not in saved:
            continue
        c, r = saved[name]
        want = (max(0, min(c, cols - 1)), max(0, min(r, rows - 1)))
        if snap or want != (c, r) or any(abs(x-want[0]) < 1 and abs(y-want[1]) < 1
                                         for x, y in placed.values()):
            want = _nearest(free, want) or want
        placed[name] = want
        _occupy(free, want)
    remaining = iter(free)
    for name in names:
        if name not in placed:
            placed[name] = next(remaining, (0, 0))
    return placed


def split_name(name, is_dir=False):
    """("report", ".pdf"), with folders and dotfiles left whole."""
    if is_dir:
        return name, ""
    for suffix in DOUBLE_SUFFIXES:
        if name.lower().endswith(suffix) and len(name) > len(suffix):
            return name[:-len(suffix)], name[-len(suffix):]
    stem, suffix = os.path.splitext(name)
    return stem, suffix


def typed_name(old, typed, is_dir=False):
    """The file name someone means by what they typed over `old`, or None to
    leave it. A name typed without its ending keeps the ending it had, as on
    macOS, so "Notes" typed over "untitled.txt" stays a text document."""
    new = " ".join(typed.split("\n")).strip()
    # "/" can't be in a file name; this is the same sign to look at.
    new = new.replace("/", "\u2215")
    if not new or new in (".", ".."):
        return None
    if not is_dir:
        suffix = split_name(old)[1]
        ending = split_name(new)[1]
        # "Dr. Lee" or "v1.2 plan" has a dot but no ending.
        plain = not ending or " " in ending or ending[1:].isdigit() or len(ending) > 6 or ending == "."
        if suffix and plain:
            new = new.rstrip(".") + suffix
    return None if new == old else new


def unique_name(folder, name, copy=False, is_dir=False):
    """A name nothing in folder has yet, so nothing is ever overwritten:
    "name 2", or "name copy" when duplicating."""
    folder = Path(folder)
    if not copy and not os.path.lexists(folder / name):
        return name
    stem, suffix = split_name(name, is_dir)
    for n in itertools.count(1):
        tail = (" copy" if n == 1 else f" copy {n}") if copy else f" {n + 1}"
        candidate = stem + tail + suffix
        if not os.path.lexists(folder / candidate):
            return candidate


def same_disk(path, folder):
    """Whether moving path into folder stays on one disk (macOS moves then,
    and copies otherwise)."""
    try:
        return os.lstat(path).st_dev == os.stat(folder).st_dev
    except OSError:
        return False


def transfer(paths, folder, move):
    """Move or copy files into folder, never overwriting.

    Returns ([where each one ended up], [what went wrong, in plain words]).
    Moving something into the folder it's already in leaves it alone; copying
    it there makes a "name copy".
    """
    folder = Path(folder)
    done, errors = [], []
    for source in map(Path, paths):
        here = source.parent == folder
        if move and here:
            done.append(source)
            continue
        is_dir = source.is_dir() and not source.is_symlink()
        if is_dir and (folder == source or source in folder.parents):
            errors.append(f"“{source.name}” can’t go inside itself.")
            continue
        target = folder / unique_name(folder, source.name, copy=here, is_dir=is_dir)
        try:
            if move:
                shutil.move(source, target)
            elif is_dir:
                shutil.copytree(source, target, symlinks=True)
            else:
                shutil.copy2(source, target, follow_symlinks=False)
        except (OSError, shutil.Error) as e:
            reason = getattr(e, "strerror", None) or "something went wrong"
            errors.append(f"Couldn’t {'move' if move else 'copy'} “{source.name}”: {reason}.")
            continue
        done.append(target)
    return done, errors


def place(fixed, wants, cols, rows, zone):
    """Where dragged icons land: {name: (column, row)}.

    `wants` is where each was let go, in fractional cells; `fixed` is where
    everything else stays. With a `zone` (in cells) an icon settles into the
    nearest free cell if it's within that of one, and otherwise stays exactly
    where it was let go. With zone None it always stays put. Either way it
    never sits on top of another icon: then it takes the nearest free cell.
    """
    taken = list(fixed.values())
    free = None
    out = {}

    def clear(cell):
        return all(abs(cell[0] - c) >= 1 or abs(cell[1] - r) >= 1 for c, r in taken)

    for name, (c, r) in wants.items():
        want = (max(0.0, min(c, cols - 1.0)), max(0.0, min(r, rows - 1.0)))
        rounded = (round(want[0]), round(want[1]))
        if zone is not None and all(abs(a-b) <= zone for a, b in zip(want, rounded)) and clear(rounded):
            spot = rounded
        elif clear(want):
            spot = want
        else:
            # Build the free list only on collision, once per group drag.
            if free is None:
                free = dict.fromkeys(itertools.product(range(cols), range(rows)))
                for point in taken:
                    _occupy(free, point)
            spot = _nearest(free, want) or want
        out[name] = spot
        taken.append(spot)
        if free is not None:
            _occupy(free, spot)
    return out
