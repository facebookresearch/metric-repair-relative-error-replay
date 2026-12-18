# When Metric Repair Must Spend a Relative-Error Budget

This reader replays the 12-setting qualification ledger, not the full study. `grid.json` records the fixed grid and gate rules. `observations.json` retains three mean relative errors (MREs), two weighted loss sums and two selected weight indices per setting. `reference.json` is used only after computation: it holds 144 displayed cells from the saved gate table, the exact ledger digest, and digests of exact fields from a separately produced verifier report for the three passing settings.

For each setting, the reader derives graph size, three diameters and pair and group counts from the family formulas. The upper bound is the maximum of the three recorded MREs. The lower bound is `(auxiliary loss sum + cross-group triple loss sum / lifted group size) / unordered pair count`. Both bounds are MRE fractions over all unordered pairs of lifted vertices, including zero-loss pairs. The reader subtracts the bounds exactly, checks the 0.5 percentage-point threshold (1/200 before percent conversion), and applies the frozen size and diameter limits. It also recomputes the descriptive seed-style gap. The two diameter numbers in the comparison column check the same formula value against the saved certificate and BFS display cells; the reader does not run BFS.

## Run offline

Use Linux and CPython 3.12, with no third-party packages. Check the archive hash against a trusted review receipt before extraction. Extract the eleven files into a fresh directory named `reader`, with directories at mode `0755` and files at `0644`. Obtain the `TREE.json` SHA-256 from the trusted review receipt or source revision, independently of the extracted files. A hash read only from a mutable extraction is not an integrity anchor. Run these commands inside `reader` with `pin` set to that SHA-256. No external inputs or output directory are needed.

```sh
unshare -Urn -- python3.12 -I -B replay.py verify --manifest-sha256 "$pin"
unshare -Urn -- python3.12 -I -B replay.py replay --manifest-sha256 "$pin"
(cd .. && unshare -Urn -- env PYTHONNOUSERSITE=1 python3.12 -B -m unittest -v reader.tests.test_replay)
unshare -Urn -- python3.12 -I -B replay.py verify --manifest-sha256 "$pin"
```

A successful replay exits 0 and prints the table followed by `PASS: 3/12 recorded settings qualify`. A missing, modified or extra member, invalid data, or comparison failure produces a nonzero exit rather than a partial pass. If `unshare` cannot create a network namespace, the isolated recipe has not run. Repeat the same commands without modifying the extraction; replay writes only to stdout.

The smallest passing setting is `(3, 6, 28)` with 9,243 vertices and a 0.520796 percentage-point gap in the reported table. This replay takes the saved errors and weighted sums as inputs. It does not regenerate graphs or distances, rederive the input sums or their witnesses, or rerun the weight search, graph checks or optimization. It neither establishes the paper's other claims nor clears its separate review threshold.

The checkout-based workflow checks consistency with the committed tree. For provenance, use the independently obtained review pin. For review guidance, see [Contributing](CONTRIBUTING.md) and the draft [Code of Conduct](CODE_OF_CONDUCT.md).

The reader includes the [MIT License](LICENSE). The Python files carry the project-specific copyright notice. This is a technical review copy, not a release; do not redistribute it.
