# Benchmark paper-readiness snapshot

This snapshot records the core files after the venue-neutral reference-release,
resource-scaling, metamorphic-contract, risk-card evidence, and clean-clone test
work completed on 2026-11-23.

The snapshot is checksum-only to avoid duplicating source and result files in
the repository. Git history preserves the corresponding bytes; `SHA256SUMS`
provides an independent inventory of the main files.

Verified state at capture:

- reference release: 17 completed rows (valuation 6, procurement 6, trading 5);
- scientific digest: `e6c44fd2fd8da2957a2c537e072d5027a744308e3d0d333f6ceafeb2399461c8`;
- resource scaling: 51 completed method-size cells, no missing resource vectors;
- metamorphic contract: 45 passed, 6 explicitly not applicable, 0 failed;
- release candidate: 331 members, deterministic archive verifier passed;
- final full test suite: 819 passed, 33 skipped.

Skipped tests are optional integrations that require paper-scale generated
results or external dataset snapshots not distributed in the source release.
Core unit, mechanism, schema, and reference-release tests remain mandatory.
