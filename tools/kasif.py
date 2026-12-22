#!/usr/bin/env python3
"""kasif CLI: JSON on stdout; exit 0 ok, 1 failed check, 2 usage, 3 blocked."""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from kasif import Blocked, CheckFailed, KasifError, UsageError, data_home  # noqa: E402
from kasif import config as cfgmod  # noqa: E402
from kasif import profile as profmod  # noqa: E402
from kasif import report as rep  # noqa: E402


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError(message)


def build_parser():
    p = Parser(prog="kasif")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    c = sub.add_parser("config")
    c.add_argument("action", choices=["get", "set"])
    c.add_argument("key", nargs="?")
    c.add_argument("value", nargs="?")
    f = sub.add_parser("fetch")
    f.add_argument("repo")
    f.add_argument("--ref")
    s = sub.add_parser("signals")
    s.add_argument("--slug", required=True)
    o = sub.add_parser("open")
    o.add_argument("--slug", required=True)
    o.add_argument("--depth", choices=list(cfgmod.DEPTHS))
    for name in ("check", "diff", "queue", "history"):
        x = sub.add_parser(name)
        x.add_argument("--dir", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--slug")
    lib = sub.add_parser("library")
    lib.add_argument("--open", action="store_true", help="open the page in the default browser")
    pb = sub.add_parser("publish")
    pb.add_argument("--dir", required=True)
    pb.add_argument("--lang", choices=["en", "tr"])
    pb.add_argument("--format", choices=["article", "page"], default="article",
                    help="article (default) or the long evidence page of older reports (page.<lang>.json)")
    pb.add_argument("--open", action="store_true", help="open the page in the default browser")
    pr = sub.add_parser("profile")
    psub = pr.add_subparsers(dest="action", required=True)
    pg = psub.add_parser("get")
    pg.add_argument("concept", nargs="?")
    ps = psub.add_parser("set")
    ps.add_argument("concept")
    ps.add_argument("level", choices=list(profmod.LEVELS))
    ps.add_argument("--evidence")
    ps.add_argument("--new", action="store_true")
    ps.add_argument("--wrong", action="store_true")
    ps.add_argument("--today", help=argparse.SUPPRESS)
    rv = psub.add_parser("review")
    rv.add_argument("concept")
    g = rv.add_mutually_exclusive_group(required=True)
    g.add_argument("--correct", action="store_true")
    g.add_argument("--wrong", action="store_true")
    rv.add_argument("--evidence")
    rv.add_argument("--today", help=argparse.SUPPRESS)
    bg = psub.add_parser("background")
    bgx = bg.add_mutually_exclusive_group()
    bgx.add_argument("--set", dest="text")
    bgx.add_argument("--clear", action="store_true")
    pd = psub.add_parser("due")
    pd.add_argument("--today", help=argparse.SUPPRESS)
    lb = sub.add_parser("lab")
    lb.add_argument("--concept", required=True)
    return p


def run(args):
    home = data_home()
    cmd = args.cmd
    if cmd == "init":
        return cfgmod.init(home), 0
    if cmd == "config":
        if args.action == "get":
            return cfgmod.get(args.key, home), 0
        if not args.key or args.value is None:
            raise UsageError("config set needs <key> <value>")
        return cfgmod.set_value(args.key, args.value, home), 0
    if cmd == "fetch":
        from kasif import fetch as fetchmod
        cfg = cfgmod.load(home)
        info = fetchmod.fetch_repo(args.repo, args.ref, home=home,
                                   timeout=cfg["clone_timeout_s"], max_mb=cfg["max_repo_mb"],
                                   github_api=cfg["github_api"])
        rep.register_repo(info["slug"], info, home)
        return info, 0
    if cmd == "signals":
        info = rep.repo_info(args.slug, home)
        return rep.collect_signals(info, home), 0
    if cmd == "open":
        return rep.open_report(args.slug, args.depth, home), 0
    if cmd == "check":
        res = rep.check_report(args.dir, home)
        return res, (0 if res["ok"] else 1)
    if cmd == "diff":
        return rep.diff_report(args.dir, home), 0
    if cmd == "list":
        return rep.list_reports(args.slug, home), 0
    if cmd == "library":
        from kasif import library as libmod
        res = libmod.build(home)
        if args.open:
            res["opened"] = libmod.open_in_browser(res["path"])
        return res, 0
    if cmd == "history":
        from kasif import history as histmod
        return histmod.build(args.dir, home), 0
    if cmd == "publish":
        from kasif import library as libmod
        if args.format == "article":
            from kasif import article as pubmod
        else:
            from kasif import publish as pubmod
        res = pubmod.publish(args.dir, args.lang, home)
        if not res["ok"]:
            return res, 1
        res["library"] = libmod.build(home)["path"]
        if args.open:
            res["opened"] = libmod.open_in_browser(res["path"])
        return res, 0
    if cmd == "queue":
        return rep.build_queue(args.dir, home), 0
    if cmd == "lab":
        return rep.make_lab(args.concept, home), 0
    if cmd == "profile":
        if args.action == "get":
            return profmod.get(args.concept, home), 0
        if args.action == "review":
            return profmod.review(args.concept, correct=args.correct, evidence=args.evidence,
                                  today=args.today, home=home), 0
        if args.action == "background":
            return profmod.background(args.text, args.clear, home), 0
        if args.action == "due":
            return profmod.due_list(args.today, home), 0
        return profmod.set_level(args.concept, args.level, evidence=args.evidence, new=args.new,
                                 wrong=args.wrong, today=args.today, home=home), 0
    raise UsageError(f"unknown command {cmd}")


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
        result, code = run(args)
    except UsageError as exc:
        return fail(str(exc), 2)
    except Blocked as exc:
        return fail(str(exc), 3)
    except CheckFailed as exc:
        return fail(str(exc), 1)
    except subprocess.TimeoutExpired as exc:
        return fail(f"timed out: {exc.cmd[0] if exc.cmd else 'command'}", 3)
    except OSError as exc:
        return fail(f"{type(exc).__name__}: {exc}", 1)
    except KasifError as exc:
        return fail(str(exc), exc.exit_code)
    except Exception as exc:  # last resort: always print JSON, never a traceback
        return fail(f"internal error: {type(exc).__name__}: {exc}", 1)
    sys.stdout.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    return code


def fail(message, code):
    sys.stdout.write(json.dumps({"ok": False, "error": message, "exit": code}, ensure_ascii=False) + "\n")
    sys.stderr.write(f"kasif: {message}\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
