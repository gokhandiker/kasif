"""Build small fake git repositories in temp dirs for tests (no network, fixed dates)."""
import os
import subprocess
from pathlib import Path

DEFAULT_DATE = "2026-01-15T12:00:00+00:00"
DEFAULT_AUTHOR = ("Ada Tester", "ada@example.com")


def _env(date, author):
    return {
        "PATH": os.environ.get("PATH", ""),
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_AUTHOR_NAME": author[0], "GIT_AUTHOR_EMAIL": author[1],
        "GIT_COMMITTER_NAME": author[0], "GIT_COMMITTER_EMAIL": author[1],
        "GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date, "LC_ALL": "C",
    }


def git(path, *args, date=DEFAULT_DATE, author=DEFAULT_AUTHOR):
    r = subprocess.run(["git", "-C", str(path), "-c", "commit.gpgsign=false",
                        "-c", "tag.gpgsign=false", *args],
                       capture_output=True, text=True, env=_env(date, author), check=True)
    return r.stdout.strip()


class FakeRepo:
    """A git repository in `path`. Usable wherever a path is expected."""

    def __init__(self, path):
        self.path = Path(path)

    def __fspath__(self):
        return str(self.path)

    def __str__(self):
        return str(self.path)

    @property
    def sha(self):
        return git(self.path, "rev-parse", "HEAD")

    def write(self, files):
        for rel, content in files.items():
            p = self.path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                p.write_bytes(content)
            else:
                p.write_text(content, encoding="utf-8")

    def commit(self, files=None, *, date=DEFAULT_DATE, author=DEFAULT_AUTHOR,
               message="commit", tag=None, annotated=False):
        self.write(files or {})
        git(self.path, "add", "-A", date=date, author=author)
        git(self.path, "commit", "-q", "--allow-empty", "-m", message, date=date, author=author)
        if tag:
            if annotated:
                git(self.path, "tag", "-a", tag, "-m", tag, date=date, author=author)
            else:
                git(self.path, "tag", tag, date=date, author=author)
        return self.sha


def make_repo(root, files, *, date=DEFAULT_DATE, author=DEFAULT_AUTHOR, tag=None,
              commits=None, name="repo", branch="main"):
    """Create root/name with an initial commit from `files` (path -> str|bytes).

    `commits`: optional list of dicts passed to FakeRepo.commit (files, date, author,
    message, tag, annotated) applied after the first commit. Returns a FakeRepo.
    """
    path = Path(root) / name
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True,
                   capture_output=True, env=_env(date, author))
    repo = FakeRepo(path)
    repo.commit(files, date=date, author=author, message="initial", tag=tag)
    for c in commits or []:
        repo.commit(**c)
    return repo


def make_bare_clone(repo, dest):
    """Bare clone of `repo` at `dest` (usable as a local clone source in tests)."""
    subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(dest)], check=True,
                   capture_output=True, env=_env(DEFAULT_DATE, DEFAULT_AUTHOR))
    return Path(dest)
