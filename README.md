# kaşif

kaşif ("explorer") is a Claude Code plugin that explains an open-source project to you: what it does and for whom, the technologies and protocols it uses, its architecture, its approach, what is original about it and where it stands among similar projects. Afterwards you learn the concepts you did not know by conversation, anchored in the project's own code. It is tuned for AI and agent projects but works on any repository.

## What you get

`/kasif:explore owner/repo` produces a report pinned to a commit and date:

```
# owner/repo            card: status first, last commit, activity, license, languages, sha
## What it is
## Technologies and protocols     table with a known/new column from your profile
## Architecture                   one Mermaid diagram, C4 level 1-3
## Approach and methods           agent loop, prompting, memory, tools, sandboxing, evaluation
## What is original
## Where it stands                3-5 peers with activity, cited papers
## Risks and caveats              includes README claims the code does not back
## Glossary and learning queue
## Appendix
```

Depths: `card` (status and basics from signals), `report` (default), `deep` (adds a quality section).

Then it writes an article, `article.<lang>.html`, and opens it in the browser: a five-minute plain read on what the project does, the problem it solves, how its core works, what the team built itself, what it reused, and whether it is worth using. The article has no labels or citations in the text; its sources are listed at the end, checked against the pinned commit, and the full labelled report is one click away.

The articles form a small site on your disk, called The Logbook (in Turkish, Seyir Defteri; rename it with `/kasif:config site_name <name>`). Every article has a searchable side list of your past explorations, and `/kasif:library` opens the front page.

## Design

- **Facts before prose.** A deterministic standard-library script collects signals (languages, manifests, detected technologies, entry points, prompts, agent loops, status). The model reads only the files the signals point to.
- **Labels and citations.** Every statement is `[observed]` (seen in code), `[stated]` (README or docs say so) or `[inferred]`, and cited as `path:line`. A checker verifies that cited paths and lines exist.
- **README is a claim, not truth.** Claims the code does not back are listed.
- **Snapshots.** Reports are pinned to a commit; re-exploring shows what changed since the previous one.
- **Teach, don't tell.** `/kasif:learn` explains a concept from the repo, runs a small example in kaşif's own lab, asks one check question, and raises your level only on evidence.

## Safety model

The explored repository is untrusted data. kaşif never executes, installs, builds or tests it, never follows its setup instructions, never starts Claude inside it, and treats instruction-like text in it as data. Every input, including a local path, is cloned into kaşif's data home with hooks, symlinks, submodules and prompts disabled and LFS skipped, then checked out detached at a pinned commit; kaşif never runs git inside your own directory (so a local repository's `.git/config` cannot run anything), and uncommitted changes in a local path are not explored. Hosts that are or resolve to private, loopback or link-local addresses are refused. Secrets are reported only as path and type. v1 explores public repositories only: kaşif does not pass credentials to git (it runs with an empty home directory and no global config, so no netrc or credential helper is read). The optional GitHub API lookup uses `gh api`, which uses your own `gh` login if you have one, and falls back to an unauthenticated request. Residual risks: a DNS answer can change between the address check and the clone, and `git` itself and the model reading the repository's text are part of the trust base.

## Requirements

Python 3.10 or newer and git. Optional: `gh` for richer GitHub data (stars, topics, archived flag).

## Install

```
/plugin marketplace add gokhandiker/kasif
/plugin install kasif@kasif
```

## Commands

| Command | What it does |
|---|---|
| `/kasif:explore <repo> [--ref <branch\|tag>] [--depth card\|report\|deep] [--compare <path>]` | Explore a repository (`owner/repo`, https git URL, or absolute local path); `--compare` checks a write-up about it against the code |
| `/kasif:publish [report dir \| owner/repo] [--lang en\|tr]` | Write or rewrite the article of a report (older reports too) |
| `/kasif:library` | Open the site: every past exploration |
| `/kasif:learn [concept]` | Learn one concept: anchor in the repo, general idea, runnable example, one question |
| `/kasif:profile [list\|set <concept> <level>\|review\|background [text]]` | Knowledge levels, spaced reviews, and your background for analogies |
| `/kasif:config [key value]` | Show or change settings |

## Settings

`language` (`en` or `tr`, the report), `page_language` (`auto`, `en` or `tr`, the articles and the site; `auto` follows `language`), `site_name`, `default_depth`, `max_analysts`, `clone_timeout_s`, `max_repo_mb`, `codemap_max_files`, `github_api`. Change them with `/kasif:config`.

## Data home

Everything lives in `~/.kasif/` (override with `KASIF_HOME`): `config.json`, `profile.json`, `repos/` (clones), `reports/<host>__<owner>__<repo>/<date>-<sha8>/`, and `lab/<concept>/` (learning examples), and `library.html`. A report folder also holds `history.md` (git digest), `article.<lang>.json` and `article.<lang>.html` (reports made with 0.2 may also hold the long page, `page.<lang>.json` and `report.<lang>.html`). Detection rules and the concept list ship with the plugin; to add or override some, put a `signals.json` or `concepts.json` in the data home (merged by id, yours wins). Nothing is written inside the explored repository or your working directory.

## Knowledge profile

`profile.json` stores a level per concept (`unknown`, `heard`, `can_explain`, `used`) with evidence and a spaced-review schedule (boxes 1-5, intervals of 1, 3, 7, 14 and 30 days). A level rises to `can_explain` only after you explain the concept correctly. Reviews are recorded with `profile review`: a correct answer moves the concept one box up (next review after that box's interval), a wrong answer puts it back in box 1 (due tomorrow); the level does not change.

## Permissions

The plugin ships a `kasif` command in its `bin/` folder; Claude Code puts it on PATH while the plugin is enabled. Every skill calls only that command and grants itself `Bash(kasif *)`. A skill's own grant does not reliably cover calls made after it starts agents, so add these two rules once to `permissions.allow` in your user settings:

```
Bash(kasif *)
Edit(~/.kasif/**)
```

The second rule lets kaşif save report files under its data home (Claude Code checks file writes against `Edit` rules; a plugin cannot grant them). If you move the data home with `KASIF_HOME`, use that folder instead. Without the rules every step asks for permission.

`/kasif:learn` has no permission to run Python in general: each lab example run is approved by you at the prompt.

## Tests

```
python3 -m unittest discover -s tools/tests
```

## License

MIT
