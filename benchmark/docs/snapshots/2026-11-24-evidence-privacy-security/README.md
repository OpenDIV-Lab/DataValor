# DataMechBench evidence, privacy, and security snapshot

This checksum-only snapshot records the benchmark after the evaluator-owned
oracle, complete representative evidence suite, and finite-domain privacy and
security audit iteration.

Frozen design and execution facts:

- three non-composable tasks and eight evaluation dimensions;
- 17 reference methods and 14/14/13 extended methods;
- 95 non-pilot representative cases: 35 valuation, 28 procurement, 32 trading;
- 2,058 completed extended-evidence rows and zero failed rows;
- 616/616 procurement rows with applicable evaluator-owned `oracle_ratio`;
- two privacy boards and seven security boards with family deduplication,
  case-macro aggregation, explicit coverage, and retained N/A reasons;
- privacy is finite-grid public-transcript disclosure, not differential privacy;
- security is finite-grid attack evidence, not a general incentive or security theorem;
- refreshed 17-row reference release with scientific digest
  `f5a61251aabd420f481d5ab029ccda5e277c9c9a006d2f3f05184ea46db58d0b`;
- reference manifest verification passed with 46 verified artifacts;
- focused release, replay, definition, and gold-suite regression: 102 passed;
- final full repository regression: 1,105 passed and 34 optional tests skipped.

Generated extended-evidence outputs remain ignored build artifacts rather than
source files. `SHA256SUMS` binds the core code, contracts, tests, documentation,
and compact reference release that produced this state.
