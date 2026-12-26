"""Reading knowledge files, so that one mistake in a file of your own never stops HouseMind
(E16.6, H5.4; audit of 0.4.58).

A house may add files of its own in ``/config/housemind``. A forgotten bracket there used to stop
the whole start: no screen, no message, and no eye on smoke or water. Now such a file is left out,
the rest is read as usual, and an administrator is told which file and what is wrong with it."""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, Concatenate

import yaml

_LOGGER = logging.getLogger(__name__)

# What was left out, and why: the path of the file, or of the folder it is in.
_LEFT_OUT: dict[Path, str] = {}


def left_out(folders: Iterable[Path]) -> dict[Path, str]:
    """What could not be read in these folders."""
    wanted = list(folders)
    return {p: why for p, why in _LEFT_OUT.items() if any(p.is_relative_to(f) for f in wanted)}


def _note(path: Path, why: str) -> None:
    if _LEFT_OUT.get(path) != why:
        _LOGGER.warning("Knowledge file left out: %s (%s)", path, why)
    _LEFT_OUT[path] = why


def read_yaml(path: Path) -> dict[Any, Any]:
    """What is in the file, by name; nothing when it cannot be read."""
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.MarkedYAMLError as err:
        mark = err.problem_mark
        _note(path, f"line {mark.line + 1}: {err.problem}" if mark else str(err.problem))
        return {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as err:
        _note(path, str(err).splitlines()[0])
        return {}
    if raw is not None and not isinstance(raw, dict):
        _note(path, "no names with a colon in it")
        return {}
    _LEFT_OUT.pop(path, None)
    return raw or {}


def forgiving[**P, T](
    load: Callable[Concatenate[list[Path], P], T],
) -> Callable[Concatenate[Path | Iterable[Path], P], T]:
    """For a function that reads the same thing from several folders, HouseMind's own first. What
    is well written but makes no sense – a word where a list belongs – makes such a function
    stumble: then every other folder counts only when it can be read."""

    @functools.wraps(load)
    def careful(folders: Path | Iterable[Path], /, *args: P.args, **kwargs: P.kwargs) -> T:
        wanted = [folders] if isinstance(folders, Path) else list(folders)
        try:
            return load(wanted, *args, **kwargs)
        except Exception:
            if len(wanted) < 2:
                raise  # HouseMind's own folder: that is a mistake of its makers
        good = wanted[:1]
        for folder in wanted[1:]:
            try:
                load([*good, folder], *args, **kwargs)
            except Exception as err:
                _note(folder, f"{type(err).__name__}: {err}")
            else:
                good.append(folder)
        return load(good, *args, **kwargs)

    return careful
