# Third-party resources

## `benchmarks_v2/`

This directory contains the externally supplied `benchmarks_v2.zip` resource. Its source code, cases, reference answers, and published results are not our implementation and must not be edited. The product has no dependency on this directory.

Provenance for the supplied archive:

- Archive SHA-256: `7dd6c9f8ff074483a3a477e8caa593c422783af6204f1bae64c200c528e63d7d`
- `benchmark.py` SHA-256: `20aafab6e95d3930856facebdc01c571ba0c60bfcc03573743e2cca2ec432e09`
- `manifest.json` SHA-256: `2d565e01863157d43734cd97a441672a9371c2cdd3b79d333221d0c687b72db6`
- Archive contents: 3,021 files; 1,000 cases and 2,003 published result files.

The archive also contains three generated `__pycache__` bytecode files. They are not source code and are omitted from the clean vendored copy; Python may generate bytecode for the running interpreter. All 3,018 authored source and data files were checked file by file against the archive, with zero missing or mismatched files.

The large corpus is kept as a local third-party resource and is not duplicated in the GitHub source tree. To reproduce a comparison, extract the supplied archive so that `third_party/benchmarks_v2/benchmark.py` and `third_party/benchmarks_v2/cases/` have the paths shown above. Do not edit the extracted files.

Only `comparison/` may load this resource, and only for an explicitly requested comparison. See `comparison/README.md` for the supported comparison mode and semantic limitations.
