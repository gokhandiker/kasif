---
name: library
description: Open the kasif library - one HTML page listing every past exploration (newest first) with its summary, card, date, commit and links to the report and the visual page, so old reports can be read again. Use when the user says "/kasif:library", "show my old reports", "eski taramalarım", "kaşif kütüphanesi".
argument-hint: ""
allowed-tools: Bash(kasif *)
---

# /kasif:library

Commands use `kasif`, the plugin's CLI (the plugin puts it on PATH).

1. `kasif init`, then `kasif library --open`. It rebuilds `library.html` in kasif's data home from every report folder and opens it in the default browser.
2. Tell the user, in the configured language (`kasif config get language`), how many projects and reports it lists and give the page path on its own line. If `opened` is false, say the page could not be opened automatically and give the path to open by hand.
3. To reopen one report in the conversation, use `kasif list` and read the chosen `report.md` with the Read tool.

The page is rebuilt from files on disk each time, so it never goes stale; nothing is uploaded anywhere.
