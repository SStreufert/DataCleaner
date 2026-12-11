# Issue tracker: Gitea

Issues live in a Gitea instance reachable via `tea.exe` at:

```
http://gitea.internal:3030
```

(The real address is internal; configure it in your local `tea` login.)

## Conventions

- **Create**: `tea issues create --title "…" --body "…"`
- **Read**: `tea issues <num>` (add `--comments` to include comments)
- **List**: `tea issues list --state open --json` (filter with `jq` as needed)
- **Comment**: `tea comment <num> --description "…"`
- **Label**: `tea issues edit <num> --add-labels <label>` / `tea issues edit <num> --remove-labels <label>` (there is no `tea label add`)
- **Close**: `tea issues close <num> --comment "…"`

## Pull‑request surface

PRs are **not** used as a request surface (default `no`). If you later want to treat external PRs as feature requests, set the flag to `yes` in this file.
