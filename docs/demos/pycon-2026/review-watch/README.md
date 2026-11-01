# Local 24/7 review watcher (example, not installed)

`pudu_agent.review_watch` reviews new git commits unattended on a Mac mini (or any machine with a local Ollama):

1. deterministic AST rules run first, with no model;
2. a local model (`gemma4:e4b` by default) reviews the bounded diff and returns schema-validated JSON;
3. code cross-checks every model finding against the diff and labels it. A well-formed answer can still point at lines
   that are not in the commit, so each finding is marked as "verificado contra el diff", "fuera del diff" or
   "corroborado por la regla determinista".

Every commit becomes one JSON line in `records.jsonl`. This folder only documents how you could run it as a launchd
agent. **Nothing here is installed by the repository, and the plist is an example, not an active configuration.**

## Try it once (no launchd)

```sh
PYTHONPATH=python python3 -m pudu_agent.review_watch \
  --repo /path/to/repo --state-dir /path/to/review-watch-state --once --max-commits 3
```

- `--once` runs a single cycle and exits (exit code 1 if the model was unreachable).
- Without `--once` it loops every `--interval` seconds (default 300) until SIGINT or SIGTERM. The current commit
  finishes, then it stops cleanly.
- A backlog is drained without waiting: when more than `--max-commits` commits are pending, the next cycle starts at once.
- The first run, without a cursor, reviews the latest `--max-commits` commits. Later runs review only the commits after
  the cursor, oldest first.

## State directory

The state directory must be outside the repository. It holds:

| File | Content |
|---|---|
| `cursor.json` | last reviewed commit; written atomically after each record |
| `records.jsonl` | one JSON record per commit: deterministic findings, model findings with their labels, risk, timings, tokens/s |
| `summary.json` | totals, findings by label, hallucinated-location rate, average wall time, tokens/s |

If the model is unreachable the commit is not recorded and the cursor does not move, so the commit is retried on the
next cycle.

## Install manually with launchctl (optional)

1. Copy `com.pudu.review-watch.plist.example` to `~/Library/LaunchAgents/com.pudu.review-watch.plist`.
2. Replace every `/ABSOLUTE/PATH/TO` value (repository, state directory, `PYTHONPATH`, log paths) and check the Python path.
3. Load it:

   ```sh
   launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.pudu.review-watch.plist
   launchctl print gui/$(id -u)/com.pudu.review-watch
   ```

4. Remove it:

   ```sh
   launchctl bootout gui/$(id -u)/com.pudu.review-watch
   rm ~/Library/LaunchAgents/com.pudu.review-watch.plist
   ```

Ollama keeps a model in memory for 5 minutes by default. With a 300 second interval it stays loaded between cycles
(about 6.3 GiB for `gemma4:e4b` at 4K context); set `OLLAMA_KEEP_ALIVE` on the Ollama server if you want it unloaded sooner.

## Safety notes

- **Read-only.** The watcher only runs `git rev-list`, `rev-parse`, `show` and `cat-file` (an allowlist in code). It never
  checks out, fetches, commits or writes inside the repository, and it never executes repository code: files are parsed with
  `ast.parse` as data. Hooks, external diff drivers and textconv do not run.
- **Loopback only.** The Ollama URL must be `http://127.0.0.1` or `http://[::1]`; cloud model tags are rejected.
- **Bounded.** Per commit: diff size, file size, prompt size (4096-token context), number of findings (at most 8) and
  string lengths are limited. Binary and non-Python files are recorded as skipped. At most `--max-commits` commits per cycle.
- **Not a verdict.** The model's risk and findings are leads for a person. A finding that is "fuera del diff" is a
  hallucinated location; a finding that is "verificado contra el diff" only means the location exists, not that the claim is
  true. Escalate to a human reviewer for high risk, security claims, or anything the deterministic rules also flag.
