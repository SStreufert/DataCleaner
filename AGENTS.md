## Agent skills

### Issue tracker
Gitea (`tea.exe`) at `http://gitea.internal:3030` (placeholder — see local config for the real address). See `docs/agents/issue-tracker.md`.

### Triage labels
Default labels — `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs
Single‑context layout (root `CONTEXT.md` + `docs/adr/`). See `docs/agents/domain.md`.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).

## Verification Checklist (run before declaring work complete)

1. **Run tests**: `python -m pytest tests/ -x -q`
2. **Run mypy on modified files**: `python -m mypy <modified_file.py> --ignore-missing-imports`
   - Check for NEW errors introduced by changes (pre-existing errors are acceptable if not in modified code)
   - Specifically verify no `reportAttributeAccessIssue` (e.g., calling `.startswith()` on non-strings)
3. **Run mypy on full project** if changes are widespread: `python -m mypy src/ --ignore-missing-imports`
4. **Check Pylance/VS Code problems panel** for red squiggles on modified files
