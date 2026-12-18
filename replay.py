# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is licensed under the MIT license found in the
# LICENSE file in the root directory of this source tree.

"""Replay the recorded relative-error qualification ledger using exact arithmetic."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import sys
from fractions import Fraction
from math import comb
from pathlib import Path
from typing import TypedDict

MANIFEST: str = "TREE.json"
FILES: tuple[str, ...] = (
    ".github/workflows/replay.yml",
    "CODE_OF_CONDUCT.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "README.md",
    "grid.json",
    "observations.json",
    "reference.json",
    "replay.py",
    "tests/test_replay.py",
)
DIRS: tuple[str, ...] = (".", ".github", ".github/workflows", "tests")
THRESHOLD: Fraction = Fraction(1, 200)
OBS_FIELDS: frozenset[str] = frozenset(
    {
        "setting",
        "table_k",
        "dual_k",
        "UB_per_truth",
        "LB_noncross_sum",
        "LB_cross_triple_sum",
    }
)
INDEPENDENT_FIELDS: tuple[str, ...] = (
    "setting",
    "n",
    "P",
    "diameters",
    "table_k",
    "dual_k",
    "UB",
    "UB_per_truth",
    "LB",
    "gap",
    "pass_half_point",
)


class ReplayError(ValueError):
    """The recorded replay could not be verified."""


class LedgerRow(TypedDict):
    setting: list[int]
    n: int
    P: int
    G: int
    diameters: list[int]
    table_k: int
    dual_k: int
    UB: str
    UB_per_truth: list[str]
    LB: str
    gap: str
    pass_half_point: bool
    seed_style_gap: str


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ReplayError(message)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(obj: object) -> bytes:
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def manifest_bytes(blobs: dict[str, bytes]) -> bytes:
    return (
        canonical(
            {
                "format": 1,
                "directories": {
                    name: {"type": "directory", "mode": "0755"} for name in DIRS
                },
                "files": {
                    name: {
                        "type": "regular",
                        "mode": "0644",
                        "size": len(blobs[name]),
                        "sha256": sha256(blobs[name]),
                    }
                    for name in FILES
                },
            }
        )
        + b"\n"
    )


def read_member(path: Path) -> bytes:
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
        f"not a single regular file: {path.name}",
    )
    require(stat.S_IMODE(info.st_mode) == 0o644, f"wrong file mode: {path.name}")
    require(0 < info.st_size <= 200_000, f"invalid member size: {path.name}")
    return path.read_bytes()


def snapshot(root: Path, pin: str) -> dict[str, bytes]:
    members = (*FILES, MANIFEST, *DIRS[1:])
    for directory in DIRS:
        path = root / directory
        mode = path.lstat().st_mode
        require(
            stat.S_ISDIR(mode) and stat.S_IMODE(mode) == 0o755,
            f"wrong directory type or mode: {directory}",
        )
        expected = {
            Path(name).name for name in members if Path(name).parent == Path(directory)
        }
        require(
            {child.name for child in path.iterdir()} == expected,
            f"member inventory mismatch: {directory}",
        )
    manifest = read_member(root / MANIFEST)
    require(sha256(manifest) == pin, "untrusted manifest SHA-256")
    blobs = {name: read_member(root / name) for name in FILES}
    # Reconstruct the only allowed manifest syntax; no manifest-supplied path is opened.
    require(manifest == manifest_bytes(blobs), "manifest or member mismatch")
    return blobs


def unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(items)
    require(len(result) == len(items), "duplicate JSON key")
    return result


def decode(data: bytes) -> object:
    return json.loads(data, object_pairs_hook=unique_object)


def exact(value: object) -> Fraction:
    if not isinstance(value, str) or not re.fullmatch(
        r"-?\d+(?:/[1-9]\d*)?", value, re.ASCII
    ):
        raise ReplayError("invalid rational")
    number = Fraction(value)
    require(str(number) == value, "noncanonical rational")
    return number


def setting(value: object) -> list[int]:
    if (
        not isinstance(value, list)
        or len(value) != 3
        or any(type(x) is not int for x in value)
    ):
        raise ReplayError("invalid setting")
    b, h, m = value
    require(
        b in (2, 3) and 1 <= h <= 12 and h < m <= 104,
        "setting outside supported family",
    )
    return [b, h, m]


def compute_row(source: object, key: list[int], weight_denominator: int) -> LedgerRow:
    if (
        not isinstance(source, dict)
        or source.keys() != OBS_FIELDS
        or setting(source["setting"]) != key
    ):
        raise ReplayError("observation schema or setting mismatch")
    table_k, dual_k = source["table_k"], source["dual_k"]
    require(
        all(type(k) is int and 0 < k < weight_denominator for k in (table_k, dual_k)),
        "invalid weight index",
    )
    errors = source["UB_per_truth"]
    require(
        isinstance(errors, list) and len(errors) == 3, "expected three truth errors"
    )
    per_truth = [exact(value) for value in errors]
    within = exact(source["LB_noncross_sum"])
    cross = exact(source["LB_cross_triple_sum"])
    require(min(*per_truth, within, cross) >= 0, "negative error term")
    b, h, m = key
    tree_size = 1 + 2 * (b**h - 1) // (b - 1)
    group = 3 * tree_size
    auxiliary = 6 * (16 * m - 1)
    n = 3 * group + auxiliary
    pairs = comb(n, 2)
    diameters = [
        max(16 * m, x * m + h) + max(16 * m, y * m + h) + 1
        for x, y in ((7, 7), (8, 16), (16, 8))
    ]
    ub = max(per_truth)
    lb = (within + cross / group) / pairs
    gap = lb - ub
    cross_share = Fraction(3 * group**2, pairs)
    aux_share = Fraction(3 * group * auxiliary + comb(auxiliary, 2), pairs)
    seed_bound = (Fraction(41, 151) - Fraction(11 * (2 * h + 2), 906 * m)) * Fraction(
        7 * m, 7 * m + 2 * h + 1
    )
    return LedgerRow(
        setting=key,
        n=n,
        P=pairs,
        G=group,
        diameters=diameters,
        table_k=table_k,
        dual_k=dual_k,
        UB=str(ub),
        UB_per_truth=[str(value) for value in per_truth],
        LB=str(lb),
        gap=str(gap),
        pass_half_point=gap >= THRESHOLD,
        seed_style_gap=str(cross_share * (seed_bound - Fraction(5, 21)) - aux_share),
    )


def compute(
    grid_bytes: bytes, observations_bytes: bytes
) -> tuple[list[LedgerRow], int]:
    grid = decode(grid_bytes)
    if not isinstance(grid, dict) or grid.keys() != {
        "settings",
        "K",
        "top_exact",
        "pass_threshold",
        "n_max",
        "diameter_bound_exclusive",
    }:
        raise ReplayError("grid schema mismatch")
    require(
        grid["K"] == 200
        and type(grid["K"]) is int
        and grid["top_exact"] == 3
        and grid["n_max"] == 100_000
        and grid["diameter_bound_exclusive"] == 4883
        and exact(grid["pass_threshold"]) == THRESHOLD,
        "grid rules mismatch",
    )
    settings = [setting(value) for value in grid["settings"]]
    require(
        len(settings) == len({tuple(key) for key in settings}) == 12,
        "expected 12 distinct settings",
    )
    sources = decode(observations_bytes)
    if not isinstance(sources, list) or len(sources) != len(settings):
        raise ReplayError("observation row count mismatch")
    rows = [
        compute_row(source, key, grid["K"])
        for source, key in zip(sources, settings, strict=True)
    ]
    qualifying = sum(
        row["pass_half_point"]
        and row["n"] <= grid["n_max"]
        and max(row["diameters"]) < grid["diameter_bound_exclusive"]
        for row in rows
    )
    return rows, qualifying


def display(row: LedgerRow) -> list[str]:
    worst = max(row["diameters"])
    return [
        *map(str, row["setting"]),
        f"{row['n']:,}",
        f"{worst} / {worst}",
        f"{row['table_k']}/200",
        f"{100 * exact(row['UB']):.6f}",
        f"{row['dual_k']}/200",
        f"{100 * exact(row['LB']):.6f}",
        f"{100 * exact(row['gap']):.6f}",
        "yes" if row["pass_half_point"] else "no",
        f"{100 * exact(row['seed_style_gap']):.4f}",
    ]


def compare(rows: list[LedgerRow], reference: bytes) -> list[list[str]]:
    expected = decode(reference)
    if not isinstance(expected, dict) or expected.keys() != {
        "reported_cells",
        "exact_ledger_sha256",
        "independent",
    }:
        raise ReplayError("reference schema mismatch")
    table = [display(row) for row in rows]
    require(table == expected["reported_cells"], "frozen table mismatch")
    require(
        sha256(canonical(rows)) == expected["exact_ledger_sha256"],
        "frozen exact ledger mismatch",
    )
    independent = [
        [
            row["setting"],
            sha256(
                canonical(
                    {
                        key: value
                        for key, value in row.items()
                        if key in INDEPENDENT_FIELDS
                    }
                )
            ),
        ]
        for row in rows
        if row["pass_half_point"]
    ]
    require(
        isinstance(expected["independent"], list)
        and len(independent) == len(expected["independent"]) == 3
        and sorted(independent) == sorted(expected["independent"]),
        "independent report mismatch",
    )
    return table


def checked_replay(blobs: dict[str, bytes]) -> str:
    rows, qualifying = compute(blobs["grid.json"], blobs["observations.json"])
    table = compare(rows, blobs["reference.json"])
    require(qualifying > 0, "no qualifying setting")
    heading = "b\th\tm\tn\tdiameter (formula / saved BFS)\ttable p\tUB %\tdual p\tLB %\tgap pp\t≥0.5 pp\tseed gap pp"
    return "\n".join(
        [
            heading,
            *("\t".join(row) for row in table),
            f"PASS: {qualifying}/{len(rows)} recorded settings qualify; 12/12 exact rows and 3/3 independent report subsets match.",
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "replay"))
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    root = Path(__file__).absolute().parent
    try:
        blobs = snapshot(root, args.manifest_sha256)
        result = "PASS: reader inventory and SHA-256 verified"
        if args.action == "replay":
            result = checked_replay(blobs)
        require(
            snapshot(root, args.manifest_sha256) == blobs,
            "reader files changed during replay",
        )
    except (OSError, TypeError, ValueError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
