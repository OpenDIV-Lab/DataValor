# DataMechBench reference release

This directory contains the compact, venue-neutral code-release contract. It
is deliberately small enough to rebuild on a CPU while exercising every one
of the 17 frozen headline methods.

## What is bound

`reference_core_manifest.json` binds:

- the three-track reference configuration and 17-method headline catalog;
- the executable Python sources needed by the reference run;
- 17 completed result rows: 6 valuation, 6 procurement, and 5 trading;
- the exact/research/practical track-native scaling ladder and its 77 result cells;
- 51 outcome-representation checks: 45 passed and 6 explicitly N/A;
- the scripts, protocol documents, templates, license, and release metadata
  required to verify or redistribute the code release.

The manifest records byte hashes and a runtime-insensitive scientific digest.
Paper manuscripts, venue records, large external datasets, and generated
experiment trees are intentionally outside this source release.

The exact scaling tier covers all 17 headline mechanisms. Research and
practical tiers use declared scalable subsets and deterministic synthetic
stress cases up to 128 owners, 24 sellers, and 1,024 participants per trading
side. These rows are implementation-scale evidence, not observed market data.

## Verify the checked-in release

From the repository root:

```bash
PYTHONPATH=src:benchmark/src python \
  benchmark/scripts/check_reference_environment.py \
  --output /tmp/datamechbench-environment.json

PYTHONPATH=src:benchmark/src python \
  benchmark/scripts/reproduce_reference_core.py \
  --verify-only \
  --report benchmark/reproduction/reproduction-report.json
```

`--verify-only` checks archive integrity. It does not count as an independent
clean-room reproduction.

## Rebuild the scientific results

```bash
PYTHONPATH=src:benchmark/src python \
  benchmark/scripts/reproduce_reference_core.py \
  --run --report /tmp/datamechbench-reference-rerun.json
```

The runner executes the reference configuration, writes the 17 result rows,
and compares their scientific digest, row counts, track counts, statuses, and
bound inputs with the manifest. Runtime-only byte differences are reported as
non-scientific differences; scientific differences fail closed.

If the checked-in result bytes are intentionally refreshed after a successful
rerun, regenerate the bound audits and manifest in this order:

```bash
PYTHONPATH=src:benchmark/src python benchmark/scripts/build_scaling_contract.py
PYTHONPATH=src:benchmark/src python benchmark/scripts/run_metamorphic_audit.py
PYTHONPATH=src:benchmark/src python benchmark/scripts/refresh_reference_manifest.py
PYTHONPATH=src:benchmark/src python \
  benchmark/scripts/reproduce_reference_core.py \
  --verify-only \
  --report benchmark/reproduction/reproduction-report.json
```

Manifest refresh is a maintainer operation, not a way to bless a failed run.
Review the rerun report before refreshing hashes.

## Build a deterministic release candidate

```bash
PYTHONPATH=src:benchmark/src python \
  benchmark/scripts/build_reference_release_candidate.py \
  --build --archive /tmp/datamechbench-reference.tar.gz \
  --sidecar /tmp/datamechbench-reference.tar.gz.json

PYTHONPATH=src:benchmark/src python \
  benchmark/scripts/build_reference_release_candidate.py \
  --verify --archive /tmp/datamechbench-reference.tar.gz \
  --sidecar /tmp/datamechbench-reference.tar.gz.json
```

The archive verifier checks the sidecar and embedded manifest, byte hashes,
member ordering, normalized metadata, path safety, duplicates, and unsupported
member types without extracting the archive.

## Evidence classes

The checked-in `reproduction-report.json` has evidence class
`internal_artifact_verification` and sets `independent_reproduction` to false.
An external reproduction should use a fresh environment, retain its operator
and platform record, and publish its own logs and hashes rather than editing
the internal report.

Optional paper-scale result bundles and third-party data snapshots have their
own licenses and release records. When absent, their integration tests are
reported as skipped; core unit, mechanism, schema, and reference-release tests
continue to run.
