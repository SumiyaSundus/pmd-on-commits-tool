# PMD-on-Commits Tool

This repository contains a tool that runs PMD on each commit of a Java git repository,
stores per-commit PMD results as JSON, and produces an aggregated summary.

## What this produces
- One JSON file per processed commit: `<commit-hash>.json`
- A summary JSON file: `summary.json` containing repository statistics and aggregated warning counts.

## Requirements
- Python 3.9+
- Java JDK (required by PMD)
- Git
- PMD (https://pmd.github.io) **installed and on PATH** or set the `PMD_CMD` environment variable to the PMD CLI.
- Python packages in `requirements.txt` (install with `pip install -r requirements.txt`)

## Quick Usage (local)
1. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
2. Provide a PMD ruleset XML (a sample `sample_ruleset.xml` is included).
3. Run the tool:
   ```
   python main.py --repo https://github.com/apache/commons-lang --ruleset sample_ruleset.xml --out results
   ```
4. Results will be written in `results/` directory.

## Docker (recommended for reproducibility)
Build:
```
docker build -t pmd-commits-tool .
```
Run (example):
```
docker run --rm -v $(pwd)/results:/workspace/results pmd-commits-tool             python main.py --repo https://github.com/apache/commons-lang --ruleset sample_ruleset.xml --out /workspace/results
```

## Notes
- The tool uses `git worktree` to create a temporary working copy for each commit so analysis can run in parallel.
- PMD must be available in the container or system. The Dockerfile tries to download PMD during build.
- Performance: the tool is designed to process commits concurrently; total runtime depends on environment and PMD configuration.
