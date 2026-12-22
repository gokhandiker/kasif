---
name: config
description: Show or change kasif settings (report language en/tr, page language, site name, default depth, analyst count, clone timeout, size limit, GitHub API use). Use when the user says "/kasif:config", "kasif settings", "report in Turkish".
argument-hint: "[<key> <value>]"
allowed-tools: Bash(kasif *)
---

# /kasif:config

Commands use `kasif`, the plugin's CLI (the plugin puts it on PATH). Single-quote every user-provided value.

Argument: `$ARGUMENTS`.

- Empty: `kasif init`, then `kasif config get`; show each key with its value and allowed range: `language` (en, tr; the report), `page_language` (auto, en, tr; the articles and the site, `auto` follows `language`), `site_name` (at most 40 letters, digits, spaces or `.` `·` `&` `-`; empty means the default, The Logbook or Seyir Defteri), `default_depth` (card, report, deep), `max_analysts`, `clone_timeout_s`, `max_repo_mb`, `codemap_max_files`, `github_api` (true/false).
- `<key> <value>`: the key must match `^[a-z_]+$` and the value must contain no quotes, and no whitespace except spaces in `site_name`, no `$`, backticks or backslashes; otherwise refuse. Run `kasif config set '<key>' '<value>'` and show the result. After changing `site_name` or `page_language`, run `kasif library` so every page shows it. If the tool rejects the value, show its message.
