# Copyright (c) Meta Platforms, Inc. and affiliates.
#
# This source code is licensed under the MIT license found in the
# LICENSE file in the root directory of this source tree.

from __future__ import annotations

import json
import unittest
from fractions import Fraction
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import ClassVar

from .. import replay


COPYRIGHT_HEADER: bytes = (
    b"# Copyright (c) Meta Platforms, Inc. and affiliates.\n"
    b"#\n"
    b"# This source code is licensed under the MIT license found in the\n"
    b"# LICENSE file in the root directory of this source tree.\n\n"
)


def check_copyright(blobs: dict[str, bytes]) -> None:
    for name, data in blobs.items():
        if not name.endswith(".py"):
            continue
        offset = 0
        for line in data.split(b"\n", 16)[:16]:
            if data.startswith(COPYRIGHT_HEADER, offset):
                break
            offset += len(line) + 1
        else:
            raise ValueError(
                f"{name}: missing approved copyright header in first 16 lines"
            )


class ReplayTest(unittest.TestCase):
    packaged_root: ClassVar[Path | None] = None
    trusted_pin: ClassVar[str | None] = None

    def setUp(self) -> None:
        source = self.packaged_root or Path(__file__).absolute().parents[1]
        self.pin = self.trusted_pin or replay.sha256(
            (source / replay.MANIFEST).read_bytes()
        )
        self.blobs = replay.snapshot(source, self.pin)
        self.root = Path(self.enterContext(TemporaryDirectory()))
        for relative in replay.DIRS:
            directory = self.root / relative
            directory.mkdir(exist_ok=True)
            directory.chmod(0o755)
        for name, data in self.blobs.items():
            self.put(name, data)
        self.put(replay.MANIFEST, (source / replay.MANIFEST).read_bytes())

    def put(self, name: str, data: bytes) -> None:
        target = self.root / name
        target.write_bytes(data)
        target.chmod(0o644)

    def repin(self, name: str, data: bytes) -> dict[str, bytes]:
        blobs = self.blobs | {name: data}
        manifest = replay.manifest_bytes(blobs)
        self.put(name, data)
        self.put(replay.MANIFEST, manifest)
        return replay.snapshot(self.root, replay.sha256(manifest))

    def test_packaged_copyright_headers(self) -> None:
        check_copyright(replay.snapshot(self.root, self.pin))

    def test_copyright_header_controls(self) -> None:
        for name in ("replay.py", "tests/test_replay.py"):
            data = self.blobs[name]
            self.assertTrue(data.startswith(COPYRIGHT_HEADER))
            body = data.removeprefix(COPYRIGHT_HEADER)
            check_copyright(self.repin(name, b"#\n" * 15 + data))
            for kind, changed in (
                ("missing", body),
                (
                    "wrong holder",
                    data.replace(b"Meta Platforms, Inc.", b"Other Corp.", 1),
                ),
                ("line 17", b"#\n" * 16 + data),
            ):
                with self.subTest(name=name, control=kind):
                    blobs = self.repin(name, changed)
                    with self.assertRaisesRegex(
                        ValueError, "missing approved copyright header"
                    ) as raised:
                        check_copyright(blobs)
                    self.assertEqual(str(raised.exception).split(":", 1)[0], name)
            self.repin(name, data)

    def test_clean_replay_repeats(self) -> None:
        output = replay.checked_replay(replay.snapshot(self.root, self.pin))
        self.assertEqual(
            output, replay.checked_replay(replay.snapshot(self.root, self.pin))
        )
        self.assertIn("PASS: 3/12 recorded settings qualify", output)
        self.assertEqual(len(output.splitlines()), 14)
        self.assertIn("3\t6\t28\t9,243\t903 / 903", output)
        self.assertEqual(replay.snapshot(self.root, self.pin), self.blobs)

    def test_exact_half_point_boundary(self) -> None:
        source = dict(
            setting=[3, 6, 28],
            table_k=74,
            dual_k=12,
            UB_per_truth=["0"] * 3,
            LB_noncross_sum="42711903/200",
            LB_cross_triple_sum="0",
        )
        row = replay.compute_row(source, [3, 6, 28], 200)
        self.assertEqual(row["P"], 42711903)
        self.assertEqual(row["gap"], "1/200")
        self.assertTrue(row["pass_half_point"])
        source["LB_noncross_sum"] = str(Fraction(42711903, 200) - Fraction(1, 10**9))
        self.assertFalse(replay.compute_row(source, [3, 6, 28], 200)["pass_half_point"])

    def test_bad_manifest_pin_and_changed_member(self) -> None:
        with self.assertRaisesRegex(replay.ReplayError, "untrusted manifest"):
            replay.snapshot(self.root, "0" * 64)
        for name in ("grid.json", "LICENSE"):
            with self.subTest(tampered=name):
                self.put(name, self.blobs[name] + b" ")
                with self.assertRaisesRegex(
                    replay.ReplayError, "manifest or member mismatch"
                ):
                    replay.snapshot(self.root, self.pin)
                self.put(name, self.blobs[name])

    def test_noncanonical_and_traversal_manifest(self) -> None:
        manifest = (self.root / replay.MANIFEST).read_bytes()
        for data in (
            b"{}\n",
            b" " + manifest,
            manifest.replace(b'"grid.json"', b'"../grid.json"'),
        ):
            with self.subTest(data=data[:20]):
                self.put(replay.MANIFEST, data)
                with self.assertRaisesRegex(
                    replay.ReplayError, "manifest or member mismatch"
                ):
                    replay.snapshot(self.root, replay.sha256(data))

    def test_missing_or_undeclared_members(self) -> None:
        for name in ("observations.json", "CODE_OF_CONDUCT.md", "CONTRIBUTING.md", "LICENSE"):
            with self.subTest(missing=name):
                (self.root / name).unlink()
                with self.assertRaisesRegex(
                    replay.ReplayError, "member inventory mismatch"
                ):
                    replay.snapshot(self.root, self.pin)
                self.put(name, self.blobs[name])
        for name in (".git", "tests/__pycache__"):
            with self.subTest(name=name):
                directory = self.root / name
                directory.mkdir()
                with self.assertRaisesRegex(
                    replay.ReplayError, "member inventory mismatch"
                ):
                    replay.snapshot(self.root, self.pin)
                directory.rmdir()

    def test_mode_and_link_controls(self) -> None:
        manifest = self.root / replay.MANIFEST
        manifest.chmod(0o600)
        with self.assertRaisesRegex(replay.ReplayError, "wrong file mode"):
            replay.snapshot(self.root, self.pin)
        manifest.chmod(0o644)
        tests = self.root / "tests"
        tests.chmod(0o700)
        with self.assertRaisesRegex(replay.ReplayError, "wrong directory type or mode"):
            replay.snapshot(self.root, self.pin)
        tests.chmod(0o755)
        grid = self.root / "grid.json"
        grid.unlink()
        grid.symlink_to("README.md")
        with self.assertRaisesRegex(replay.ReplayError, "not a single regular file"):
            replay.snapshot(self.root, self.pin)
        grid.unlink()
        grid.hardlink_to(self.root / "README.md")
        with self.assertRaisesRegex(replay.ReplayError, "not a single regular file"):
            replay.snapshot(self.root, self.pin)

    def test_duplicate_json_keys_and_rows(self) -> None:
        with self.assertRaisesRegex(replay.ReplayError, "duplicate JSON key"):
            replay.compute(b'{"K":200,"K":200}', self.blobs["observations.json"])
        grid = json.loads(self.blobs["grid.json"])
        grid["settings"][1] = grid["settings"][0]
        with self.assertRaisesRegex(replay.ReplayError, "12 distinct settings"):
            replay.compute(replay.canonical(grid), self.blobs["observations.json"])
        observations = json.loads(self.blobs["observations.json"])
        observations[1] = observations[0]
        with self.assertRaisesRegex(
            replay.ReplayError, "observation schema or setting mismatch"
        ):
            replay.compute(self.blobs["grid.json"], replay.canonical(observations))

    def test_repin_changed_weight_fails_table(self) -> None:
        observations = json.loads(self.blobs["observations.json"])
        observations[0]["table_k"] += 1
        blobs = self.repin("observations.json", replay.canonical(observations))
        with self.assertRaisesRegex(replay.ReplayError, "frozen table mismatch"):
            replay.checked_replay(blobs)

    def test_repin_sub_display_drift_fails_exact_comparison(self) -> None:
        observations = json.loads(self.blobs["observations.json"])
        value = Fraction(observations[0]["LB_noncross_sum"])
        observations[0]["LB_noncross_sum"] = str(value + Fraction(1, 10**12))
        blobs = self.repin("observations.json", replay.canonical(observations))
        with self.assertRaisesRegex(replay.ReplayError, "frozen exact ledger mismatch"):
            replay.checked_replay(blobs)

    def test_repin_bad_independent_report_fails(self) -> None:
        reference = json.loads(self.blobs["reference.json"])
        reference["independent"][0][1] = "0" * 64
        blobs = self.repin("reference.json", replay.canonical(reference))
        with self.assertRaisesRegex(replay.ReplayError, "independent report mismatch"):
            replay.checked_replay(blobs)
