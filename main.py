#!/usr/bin/env python3
import argparse
import os
import tempfile
import json
import shutil
import subprocess
from pathlib import Path
from git import Repo
from multiprocessing import Pool, cpu_count

def detect_pmd_cmd():
    # Use environment variable if provided, else try 'pmd' on PATH
    pmd = os.environ.get('PMD_CMD', 'pmd')
    # Quick check: try `pmd --version`
    try:
        subprocess.run([pmd, '--version'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        return pmd
    except Exception:
        # fallback to 'run.sh' style script inside PMD distribution: user must ensure PMD_HOME on PATH
        return pmd

def list_commits(repo):
    # Return commit hashes in chronological order (oldest first)
    commits = list(repo.iter_commits('--all'))
    commits.reverse()
    return [c.hexsha for c in commits]

def count_java_files(path):
    count = 0
    for root, _, files in os.walk(path):
        for f in files:
            if f.endswith('.java'):
                count += 1
    return count

def run_pmd_on_dir(pmd_cmd, target_dir, ruleset, out_file):
    # Create output directory if needed
    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    # PMD command (assumes 'pmd' command is available). Format JSON output.
    cmd = [pmd_cmd, 'check', '--dir', str(target_dir), '--rulesets', str(ruleset), '--format', 'json', '--report-file', str(out_file)]
    # Some PMD distributions use "pmd" differently; if this fails, user should set PMD_CMD appropriately.
    try:
        subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, cwd=target_dir)
    except subprocess.CalledProcessError as e:
        # Try alternative CLI: pmd -d <dir> -R <ruleset> -f json -r <out>
        try:
            alt = [pmd_cmd, '-d', str(target_dir), '-R', str(ruleset), '-f', 'json', '-r', str(out_file)]
            subprocess.run(alt, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, cwd=target_dir)
        except Exception as e2:
            # Write an empty JSON with error info so downstream processing continues
            with open(out_file, 'w') as f:
                json.dump({"error": "pmd_failed", "message": str(e2)}, f)
            return False
    return True

def process_commit(args):
    repo_path, commit_hash, pmd_cmd, ruleset_path, out_dir, repo_workdir = args
    worktree_dir = os.path.join(repo_workdir, commit_hash)
    # Ensure clean removal later
    try:
        # Create worktree for this commit
        subprocess.run(['git', 'worktree', 'add', '--detach', worktree_dir, commit_hash], check=True, cwd=repo_path, stdout=subprocess.DEVNULL)
        java_count = count_java_files(worktree_dir)
        commit_out = os.path.join(out_dir, f'{commit_hash}.json')
        # Run PMD
        ok = run_pmd_on_dir(pmd_cmd, worktree_dir, ruleset_path, commit_out)
        # Read PMD output if exists
        warnings = []
        total_warnings = 0
        rule_counts = {}
        if os.path.exists(commit_out):
            try:
                with open(commit_out, 'r') as f:
                    data = json.load(f)
                # PMD JSON format varies; attempt to parse defensively
                if isinstance(data, dict) and data.get('errors'):
                    # handle errors
                    pass
                # If data is an array of file reports
                if isinstance(data, list):
                    for file_rep in data:
                        violations = file_rep.get('violations') or file_rep.get('warnings') or []
                        for v in violations:
                            rule = v.get('rule') or v.get('ruleName') or v.get('ruleId') or 'UNKNOWN'
                            rule_counts[rule] = rule_counts.get(rule, 0) + 1
                            total_warnings += 1
                elif isinstance(data, dict) and data.get('files'):
                    for file_rep in data.get('files', []):
                        for v in file_rep.get('violations', []):
                            rule = v.get('rule') or v.get('ruleName') or 'UNKNOWN'
                            rule_counts[rule] = rule_counts.get(rule, 0) + 1
                            total_warnings += 1
                elif isinstance(data, dict) and data.get('error'):
                    # nothing to add
                    pass
            except Exception:
                pass
        # Clean up worktree
        try:
            subprocess.run(['git', 'worktree', 'remove', worktree_dir, '--force'], check=True, cwd=repo_path, stdout=subprocess.DEVNULL)
        except Exception:
            # best effort cleanup
            shutil.rmtree(worktree_dir, ignore_errors=True)
        return {
            "commit": commit_hash,
            "java_files": java_count,
            "num_warnings": total_warnings,
            "rule_counts": rule_counts
        }
    except Exception as e:
        # ensure no leftover
        shutil.rmtree(worktree_dir, ignore_errors=True)
        return {
            "commit": commit_hash,
            "java_files": 0,
            "num_warnings": 0,
            "rule_counts": {},
            "error": str(e)
        }

def aggregate_results(results, out_location):
    num_commits = len(results)
    total_java = sum(r.get('java_files',0) for r in results)
    total_warnings = sum(r.get('num_warnings',0) for r in results)
    avg_java = total_java / num_commits if num_commits else 0
    avg_warnings = total_warnings / num_commits if num_commits else 0
    warning_stats = {}
    for r in results:
        for rule, c in r.get('rule_counts', {}).items():
            warning_stats[rule] = warning_stats.get(rule, 0) + c
    summary = {
        "location": str(out_location),
        "stat_of_repository": {
            "number_of_commits": num_commits,
            "avg_of_num_java_files": avg_java,
            "avg_of_num_warnings": avg_warnings
        },
        "stat_of_warnings": warning_stats
    }
    return summary

def main():
    parser = argparse.ArgumentParser(description='Run PMD for each commit in a Java git repo.')
    parser.add_argument('--repo', required=True, help='Git repository URL or local path')
    parser.add_argument('--ruleset', required=True, help='PMD ruleset XML path')
    parser.add_argument('--out', default='results', help='Output directory (one JSON per commit + summary.json)')
    parser.add_argument('--workers', type=int, default=max(1, cpu_count()-1), help='Number of parallel workers')
    args = parser.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Clone or open repo
    repo_input = args.repo
    if os.path.exists(repo_input):
        repo_path = os.path.abspath(repo_input)
        repo = Repo(repo_path)
    else:
        tmpdir = tempfile.mkdtemp(prefix='pmd_repo_')
        print('Cloning repository (this may take a while)...')
        repo = Repo.clone_from(repo_input, tmpdir)
        repo_path = tmpdir

    # Prepare a separate area for worktrees
    repo_workdir = os.path.join(repo_path, '.git', 'worktrees')
    os.makedirs(repo_workdir, exist_ok=True)

    commits = list_commits(repo)
    print(f'Commits to process: {len(commits)}')

    pmd_cmd = detect_pmd_cmd()
    ruleset_path = os.path.abspath(args.ruleset)

    # Prepare args for parallel processing
    task_args = []
    for c in commits:
        task_args.append((repo_path, c, pmd_cmd, ruleset_path, str(out_dir), repo_workdir))

    # Run with a pool
    workers = min(args.workers, len(task_args)) if task_args else 1
    with Pool(processes=workers) as pool:
        results = pool.map(process_commit, task_args)

    # Save per-commit JSON (summary already includes per-commit info aggregated)
    for r in results:
        commit_file = out_dir / f'{r["commit"]}.json'
        with open(commit_file, 'w') as f:
            json.dump(r, f, indent=2)

    summary = aggregate_results(results, os.path.abspath(out_dir))
    with open(out_dir / 'summary.json', 'w') as f:
        json.dump(summary, f, indent=2)

    print('Done. Results saved in', out_dir)

if __name__ == '__main__':
    main()
