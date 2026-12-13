# Replaying the #968 bias qualification

From the repository root, use fresh record IDs for each run. The ledger and
63-point Iq drivers use a temporary checkout of the pre-adoption commit
`6ea8be6c3999a30a0cffddb2ff7053437dc6ae21`. Their `record` leg is the unpatched
baseline. The `dr013` and `k2h` legs use the original candidate patches from that
commit.

```sh
python3 sim/bin/bias-retopo-ledger.py --record-id replay-ledger
python3 sim/bin/bias-retopo-iq63.py --record-id replay-iq63
```

The PSRR and loop-gain drivers use the same historical checkout for the archived
DR-013, ratio-A and k2h patches. The [#492 record](20261104-ratio-a-492/record.md)
includes both ratio-A replay commands.

```sh
python3 sim/bin/bias-retopo-pvt.py psrr --patch sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch --record-id replay-psrr-k2h
python3 sim/bin/bias-retopo-pvt.py loop --patch sim/bias-retopo/20261207-highvin-iq-968/candidate-k2h.patch --record-id replay-loop-k2h
```

For PSRR or loop gain on the adopted schematic, use `--design record` with no
patch. To test a new candidate on the current design, pass its path as
`--patch path/to/new-candidate.patch` with the default design selection.
