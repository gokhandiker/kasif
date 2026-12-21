---
name: profile
description: Show or update the kasif knowledge profile - concept levels (unknown, heard, can_explain, used) and spaced-review due dates - and run due reviews. Use when the user says "/kasif:profile", "what do I know", "review my concepts".
argument-hint: "[list | set <concept> <level> | review | background [text]]"
allowed-tools: Bash(kasif *), Read, AskUserQuestion
---

# /kasif:profile

Commands use `kasif`, the plugin's CLI (the plugin puts it on PATH). Single-quote every user-provided value. Concept ids match `^[a-z0-9][a-z0-9-]*$`; levels are `unknown`, `heard`, `can_explain`, `used`.

Argument: `$ARGUMENTS`; empty means `list`.

- **list**: `kasif profile get`; show concepts grouped by level, with due dates.
- **set `<concept>` `<level>`**: `heard` or `used` are accepted on the user's word: `kasif profile set '<concept>' <level> --evidence 'user stated'`. `can_explain` only after the user explains the concept correctly in this conversation: ask one question first, judge the answer, then set it with the evidence. If the concept id is unknown to kasif (not in the plugin's concept list, for example an id taken from a report glossary), add `--new`; the id must be kebab-case: lowercase letters, digits and single hyphens, at most 60 characters.
- **background [text]**: without text, `kasif profile background` shows what kaşif knows about the user's background (used for analogies in pages and primers). With text, remove any `'` characters and run `kasif profile background --set '<text>'` (one line, at most 600 characters). `kasif profile background --clear` removes it.
- **review**: `kasif profile due`. For each due concept (at most 5 per session) ask one check question, judge it, and record the result with `kasif profile review '<concept>' --correct --evidence '<what they recalled>'` (box up by one, next review after that box's interval; the level does not change) or `kasif profile review '<concept>' --wrong --evidence '<what was wrong>'` (box 1, due tomorrow, level unchanged). To raise a level after a review, use `profile set` with evidence as above. Light Socratic tone, no quizzing loops.
