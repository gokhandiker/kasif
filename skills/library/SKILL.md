---
name: library
description: Open the user's site of past explorations - a front page with every project, newest first, and a side list on every article for moving between them. Use when the user says "/kasif:library", "open my site", "show my old reports", "Seyir Defteri", "eski taramalarım", "kaşif kütüphanesi".
argument-hint: ""
allowed-tools: Bash(kasif *)
---

# /kasif:library

Commands use `kasif`, the plugin's CLI (the plugin puts it on PATH).

1. `kasif init`, then `kasif library --open`. It rebuilds the front page (`library.html` in kasif's data home) and the side list of every article, and opens the front page in the default browser.
2. Tell the user, in the configured language (`kasif config get language`), the site's name (`site`), how many projects it lists and the page path on its own line. If `opened` is false, say the page could not be opened automatically and give the path to open by hand.
3. A project marked "report only" has no article yet: offer `/kasif:publish <owner/repo>`.
4. To reopen one report in the conversation, use `kasif list` and read the chosen `report.md` with the Read tool.

The page is rebuilt from files on disk each time, so it never goes stale; nothing is uploaded anywhere.
