#!/usr/bin/env python3
"""Install, check or remove agent-guardrails in a Claude Code config folder.

    python3 install.py              register the hooks, copy the subagents and skills
    python3 install.py --dry-run    show what would change, write nothing
    python3 install.py --doctor     check an existing install and run the live block demo
    python3 install.py --uninstall  remove exactly what the installer added

Standard library only. settings.json is backed up before every change, the write is atomic,
and running the installer twice changes nothing the second time. Hooks that other tools
registered are left alone.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent
HOOKS = [  # (event, matcher or None, script)
    ("PreToolUse", "Bash", "safe_delete_guard.py"),
    ("PreToolUse", "*", "repeat_guard.py"),
    ("PreToolUse", "*", "rule_guard.py"),
    ("Stop", None, "review_gate.py"),
    ("Stop", None, "promise_gate.py"),
    ("UserPromptSubmit", None, "correction_log.py"),
]
COPIES = [  # same relative path in this repo and in the Claude Code config folder
    "agents/reviewer.md",
    "agents/scout.md",
    "skills/encode-the-fix/SKILL.md",
    "skills/harness-review/SKILL.md",
]
PLUGIN_ID = "agent-guardrails@"
MANIFEST = "agent-guardrails.manifest.json"  # which files this installer created, with their hash


class Abort(Exception):
    """Stop without having changed anything."""


def config_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def quote(path: Path) -> str:
    """Quote a path for the shell Claude Code runs hooks in."""
    text = path.as_posix()
    if os.name != "nt":
        return shlex.quote(text)
    # Windows: double quotes, which cannot hold these.
    if any(ch in text for ch in '"$`'):
        raise Abort(f'the path {text} contains one of " $ ` and cannot be quoted safely on Windows. '
                    "Clone the repo into a folder without them. Nothing was changed.")
    return f'"{text}"'


def python_cmd() -> str:
    """The interpreter to put in settings.json: plain python3 where that is new enough, else the one running now."""
    if os.name != "nt" and shutil.which("python3"):
        probe = subprocess.run(["python3", "-c", "import sys; sys.exit(sys.version_info < (3, 10))"], capture_output=True)
        if probe.returncode == 0:
            return "python3"
    return quote(Path(sys.executable))


def hook_command(script: str) -> str:
    """Python exits with 2 when a file is missing, and 2 means "block" to Claude Code. So a deleted or moved
    folder would lock the user out of every tool. Test for the file first and let everything through without it."""
    path = quote(REPO / "hooks" / script)
    if os.name == "nt":  # for Git Bash, which Claude Code uses on Windows when it is installed
        run = ("import os,sys;__file__=sys.argv[1];sys.path.insert(0,os.path.dirname(__file__));"
               "os.path.isfile(__file__) and exec(open(__file__,encoding='utf-8').read())")
        return f'{python_cmd()} -c "{run}" {path}'
    return f"[ ! -f {path} ] || {python_cmd()} {path}"


def is_ours(command: object, script: str | None = None) -> bool:
    """True only for a command that runs our script: from this checkout, or from any folder named
    agent-guardrails (the older manual install). Someone else's hooks/repeat_guard.py never matches."""
    text = str(command).replace("\\", "/")
    names = [script] if script else [h[2] for h in HOOKS]
    return any((REPO / "hooks" / name).as_posix() in text or f"agent-guardrails/hooks/{name}" in text
               for name in names)


def load_settings(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8") or "{}")
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise Abort(f"{path} is not valid JSON ({exc}). Nothing was changed. Fix the file, then run again.")
    if not isinstance(data, dict) or not isinstance(data.get("hooks", {}), dict):
        raise Abort(f"{path} has an unexpected shape (top level and \"hooks\" must be objects). Nothing was changed.")
    return data


def _groups(settings: dict, event: str) -> list:
    groups = settings.get("hooks", {}).get(event, [])
    if not isinstance(groups, list):
        raise Abort(f'"hooks.{event}" in settings.json is not a list. Nothing was changed.')
    return groups


def up_to_date(command: object, script: str) -> bool:
    """Runs this checkout's script and tests for the file first. Which Python it uses is the user's business."""
    text = str(command)
    return quote(REPO / "hooks" / script) in text and ("[ ! -f " in text or "os.path.isfile" in text)


def our_hooks(settings: dict, event: str, script: str) -> list[dict]:
    return [h for g in _groups(settings, event) if isinstance(g, dict) and isinstance(g.get("hooks"), list)
            for h in g["hooks"] if isinstance(h, dict) and is_ours(h.get("command"), script)]


def add_hooks(settings: dict) -> list[str]:
    added = []
    for event, matcher, script in HOOKS:
        mine = our_hooks(settings, event, script)
        if mine:
            if not up_to_date(mine[0].get("command"), script):  # version 1 wording, or the folder has moved
                mine[0]["command"] = hook_command(script)
                mine[0].setdefault("timeout", 15)
                added.append(f"{event}: {script} (replaces an older entry)")
            if len(mine) > 1:  # two copies would count every call twice
                extra = {id(h) for h in mine[1:]}
                for group in _groups(settings, event):
                    if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                        group["hooks"] = [h for h in group["hooks"] if id(h) not in extra]
                settings["hooks"][event] = [g for g in _groups(settings, event) if not isinstance(g, dict) or g.get("hooks") != []]
                added.append(f"{event}: {script} (removed a duplicate)")
            continue
        group: dict = {"hooks": [{"type": "command", "command": hook_command(script), "timeout": 15}]}
        if matcher:
            group = {"matcher": matcher, **group}
        settings.setdefault("hooks", {}).setdefault(event, []).append(group)
        added.append(f"{event}: {script}")
    return added


def remove_hooks(settings: dict) -> list[str]:
    removed = []
    hooks = settings.get("hooks", {})
    for event in list(hooks):
        kept_groups = []
        for group in _groups(settings, event):
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                kept_groups.append(group)
                continue
            kept = [h for h in group["hooks"] if not (isinstance(h, dict) and is_ours(h.get("command")))]
            removed += [f"{event}: {h.get('command')}" for h in group["hooks"] if h not in kept]
            if kept:
                kept_groups.append({**group, "hooks": kept})
        if kept_groups:
            hooks[event] = kept_groups
        else:
            del hooks[event]
    if "hooks" in settings and not hooks:
        del settings["hooks"]
    return removed


def write_private(path: Path, text: str) -> None:
    """Replace a file in one step. Follows a symlink to the real file and keeps its permissions (new files: only you)."""
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.tmp-{os.getpid()}")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as fh:
        fh.write(text)
    if path.exists():
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


def save_settings(path: Path, settings: dict) -> Path | None:
    """Back up the old file, then replace it atomically. Returns the backup path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if path.exists():
        backup = path.with_name(f"{path.name}.bak-agent-guardrails-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}")
        shutil.copy2(path, backup)
    write_private(path, json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
    return backup


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_manifest(cfg: Path) -> dict[str, str]:
    """{relative path: hash when we wrote it}. Version 1 stored agent names only, so no hash."""
    try:
        data = json.loads((cfg / MANIFEST).read_text(encoding="utf-8"))
        known = {f"agents/{n}": "" for n in data.get("agents", [])}
        known.update(data.get("files", {}))
        return {k: str(v) for k, v in known.items() if k in COPIES}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def plugin_installed(cfg: Path) -> bool:
    try:
        return PLUGIN_ID in (cfg / "plugins" / "installed_plugins.json").read_text(encoding="utf-8")
    except OSError:
        return False


def demo() -> bool:
    """Feed the delete guard a fake dangerous command and confirm that it blocks."""
    command = "r" + "m -rf ./everything"
    event = {"tool_name": "Bash", "tool_input": {"command": command}, "session_id": "install-demo"}
    with tempfile.TemporaryDirectory() as scratch:  # keep the demo out of the user's own event log
        proc = subprocess.run([sys.executable, str(REPO / "hooks" / "safe_delete_guard.py")],
                              input=json.dumps(event), text=True, capture_output=True,
                              env={**os.environ, "AGENT_GUARDRAILS_STATE": scratch})
    print(f"  Demo: pretended the agent ran  {command}")
    if proc.returncode == 2:
        print(f"  Result: BLOCKED. The agent would be told: {proc.stderr.strip()}")
        return True
    print(f"  Result: NOT blocked (exit {proc.returncode}). Something is wrong; please open an issue.")
    return False


def install(cfg: Path, dry: bool) -> int:
    if plugin_installed(cfg):
        raise Abort("agent-guardrails is already installed as a Claude Code plugin. Use one route only "
                    "(two copies would count every tool call twice). Nothing was changed.")
    path = cfg / "settings.json"
    settings = load_settings(path)
    added = add_hooks(settings)
    tag = "Would" if dry else "Did"
    print(f"agent-guardrails -> {cfg}" + ("   (dry run: nothing is written)" if dry else ""))

    print("1. Hooks in settings.json")
    if not added:
        print("  Already registered. No change.")
    else:
        backup = None if dry else save_settings(path, settings)
        for item in added:
            print(f"  {tag} register {item}")
        if backup:
            print(f"  Backup of your old file: {backup}")

    print("2. Subagents and skills")
    created = read_manifest(cfg)
    for name in COPIES:
        src, dst = REPO / name, cfg / name
        if dst.exists() and dst.read_bytes() == src.read_bytes():
            print(f"  {name}: already there. No change.")
            if name in created:
                created[name] = digest(src)
            continue
        if dst.exists() and name not in created:
            print(f"  {name}: you already have your own file with this name. Kept yours.")
            continue
        if dst.exists() and digest(dst) != created[name]:
            print(f"  {name}: you edited the copy we installed. Kept your edits.")
            continue
        verb = "update" if dst.exists() else "copy"
        if not dry:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dst)
            created[name] = digest(src)
        print(f"  {tag} {verb} {name} -> {dst}")
    if created and not dry:
        (cfg / MANIFEST).write_text(json.dumps({"files": created}, indent=1) + "\n", encoding="utf-8")

    print("3. Proof that it works")
    ok = demo()
    print("\nDone." if not dry else "\nDry run finished.", "Restart Claude Code (or open a new session) so it loads the hooks.")
    print(f"Optional rule file to adapt: {REPO / 'templates' / 'CLAUDE.md'}")
    print(f"Check later:  {python_cmd()} {quote(REPO / 'install.py')} --doctor")
    print(f"Every week:   {python_cmd()} {quote(REPO / 'harness.py')} weekly <your project folders>")
    print(f"Remove:       {python_cmd()} {quote(REPO / 'install.py')} --uninstall")
    return 0 if ok else 1


def uninstall(cfg: Path, dry: bool) -> int:
    path = cfg / "settings.json"
    settings = load_settings(path)
    removed = remove_hooks(settings)
    tag = "Would remove" if dry else "Removed"
    print(f"agent-guardrails uninstall -> {cfg}" + ("   (dry run)" if dry else ""))
    if removed and not dry:
        print(f"  Backup of your old file: {save_settings(path, settings)}")
    for item in removed:
        print(f"  {tag} hook {item}")
    if not removed:
        print("  No agent-guardrails hooks found in settings.json.")
    created = read_manifest(cfg)
    for name in COPIES:
        dst = cfg / name
        if not dst.exists():
            continue
        if name in created and digest(dst) in (created[name], digest(REPO / name)):
            if not dry:
                dst.unlink()
                if name.startswith("skills/") and not any(dst.parent.iterdir()):
                    dst.parent.rmdir()
            print(f"  {tag} {dst}")
        elif name in created:
            print(f"  Kept {dst} (you edited it after install).")
        else:
            print(f"  Kept {dst} (this installer did not create it, so it is yours).")
    if not dry and (cfg / MANIFEST).exists():
        (cfg / MANIFEST).unlink()
    leftovers = [REPO, *sorted(cfg.glob("settings.json.bak-agent-guardrails-*")), cfg / "guardrail-rules.json",
                 Path(os.environ.get("AGENT_GUARDRAILS_STATE") or Path.home() / ".cache" / "agent-guardrails")]
    print("Left for you to keep or move to the trash:")
    for path in leftovers:
        if path.exists():
            print(f"  {path}")
    return 0


def doctor(cfg: Path) -> int:
    settings = load_settings(cfg / "settings.json")
    print(f"agent-guardrails doctor -> {cfg}")
    ok = True
    for event, _, script in HOOKS:
        mine = our_hooks(settings, event, script)
        good = len(mine) == 1 and up_to_date(mine[0].get("command"), script)
        ok &= good
        print(f"  {'ok     ' if good else 'STALE  ' if mine else 'MISSING'} {event}: {script}")
        if mine and not good:
            print("          points to another folder or an older version. Run install.py from the folder you want to use.")
    for name in COPIES:
        found = (cfg / name).exists()
        ok &= found
        print(f"  {'ok     ' if found else 'MISSING'} {name}")
    if plugin_installed(cfg):
        print("  note: the plugin copy is installed too. Keep only one route.")
    print("Firing each guard once with a bad and a good example:")
    ok &= subprocess.run([sys.executable, str(REPO / "harness.py"), "check"]).returncode == 0
    print("All good." if ok else "Problems found. Run install.py again, or see INSTALL.md.")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install, check or remove agent-guardrails for Claude Code.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--uninstall", action="store_true", help="remove what the installer added")
    mode.add_argument("--doctor", action="store_true", help="check the install and run the block demo")
    parser.add_argument("--dry-run", action="store_true", help="show the changes without writing them")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)  # keep our lines and the demo's lines in order when piped
    if sys.version_info < (3, 10):
        print("agent-guardrails needs Python 3.10 or newer.", file=sys.stderr)
        return 1
    cfg = config_dir()
    try:
        if args.doctor:
            return doctor(cfg)
        if args.uninstall:
            return uninstall(cfg, args.dry_run)
        return install(cfg, args.dry_run)
    except Abort as exc:
        print(f"agent-guardrails: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
