"""Run from the primary checkout. Codex edits only the separate merge worktree."""

import argparse
import datetime as dt
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REMOTES = {
    "origin": "https://github.com/wan88888/gameart-studio.git",
    "upstream": "https://github.com/0x0funky/agent-sprite-forge.git",
}
FORGE = Path.home() / ".codex/venvs/agent-sprite-forge/bin/forge-python"
README = ("README.md", "README.zh-CN.md")


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def git(path, *args, allowed=(0,)):
    result = subprocess.run(
        [
            "git",
            "-c",
            "credential.helper=",
            "-c",
            "credential.helper=!gh auth git-credential",
            "-c",
            "rerere.enabled=false",
            *args,
        ],
        check=False,
        cwd=path,
        capture_output=True,
        text=True,
        timeout=180,
        stdin=subprocess.DEVNULL,
    )
    require(
        result.returncode in allowed,
        result.stderr.strip() or result.stdout.strip() or f"git {args[0]} 失败",
    )
    return result.stdout.rstrip("\n")


def rev(path, ref):
    return git(path, "rev-parse", "--verify", ref)


def contains(path, tip, base):
    return git(path, "merge-base", tip, base) == base


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def resolve_readmes(path, base, ours, theirs):
    """Only resolve the known insertion after the heading. Preserve all upstream content."""
    conflicts = git(path, "diff", "--name-only", "--diff-filter=U").splitlines()
    for name in set(conflicts).intersection(README):
        if git(path, "ls-files", "-u", "--", name).count("\n") != 2:
            continue
        old, local, new = (
            git(path, "show", f"{ref}:{name}").splitlines(True) for ref in (base, ours, theirs)
        )
        if (
            len(old) < 2
            or old[:2] != new[:2]
            or len(local) != len(old) + 2
            or local[:2] + local[4:] != old
            or "](./studio/README.md)" not in local[2]
            or local[3].strip()
            or "studio/README.md" in "".join(new)
        ):
            continue
        target = path / name
        if target.is_symlink():
            continue
        target.write_text("".join(new[:2] + local[2:4] + new[2:]) + "\n")
        git(path, "add", "--", name)
    return git(path, "diff", "--name-only", "--diff-filter=U").splitlines()


def checks(path, logs):
    allowed = {"PATH", "HOME", "USER", "TMPDIR", "LANG", "LC_ALL", "VIRTUAL_ENV", "SHELL"}
    env = {k: v for k, v in os.environ.items() if k in allowed}
    # A desktop run may not have loaded the user's interactive nvm shell profile.
    if not shutil.which("npm", path=env["PATH"]):
        candidates = sorted((Path.home() / ".nvm/versions/node").glob("v24.*/bin/npm"))
        require(candidates, "找不到 npm，请检查 Node 安装")
        env["PATH"] = str(candidates[-1].parent) + os.pathsep + env["PATH"]
    env.update(FORGE_MAX_PAID_REQUESTS="0", GIT_TERMINAL_PROMPT="0", CI="1")
    deps = ROOT / ".tmp/sync-tools/pytest"
    steps = []
    if not (deps / "pytest/__init__.py").exists() or not (deps / "jsonschema/__init__.py").exists():
        steps.append(
            (
                "dependencies",
                [
                    "uv",
                    "pip",
                    "install",
                    "--python",
                    sys.executable,
                    "--target",
                    deps,
                    "pytest==9.2.0",
                    "jsonschema==4.26.0",
                ],
            )
        )
    if path != ROOT:
        steps.append(
            ("npm", ["npm", "ci", "--ignore-scripts", "--prefer-offline", "--no-audit", "--no-fund"])
        )
    steps.extend(
        [
            ("sync", [FORGE, "-m", "unittest", "discover", "-s", "automation", "-p", "test_*.py"]),
            ("backend", ["npm", "test"]),
            ("browser", ["npm", "run", "test:browser"]),
            (
                "forge",
                [
                    FORGE,
                    "-c",
                    (
                        "import sys; sys.path.insert(0,sys.argv[1]); import pytest; "
                        "sys.exit(pytest.main(['-q','--tb=short','tests']))"
                    ),
                    deps,
                ],
            ),
        ]
    )
    for name, cmd in steps:
        # Forge's embedded node:test assertions parse TAP, while Node 24 defaults to spec.
        if name == "forge":
            env["NODE_OPTIONS"] = "--test-reporter=tap"
        log = logs / f"{name}.log"
        print(f"运行 {name}  {log}", flush=True)
        with log.open("w") as out:
            result = subprocess.run(
                cmd,
                check=False,
                cwd=path,
                env=env,
                stdout=out,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                timeout=3600,
            )
        print("\n".join(log.read_text(errors="replace").splitlines()[-5:]), flush=True)
        require(result.returncode == 0, f"{name} 未通过，请查看 {log}")


class Sync:
    def __init__(self, root, remotes=REMOTES):
        self.root = root
        self.remotes = remotes
        self.home = root / ".tmp/upstream-sync"
        self.home.mkdir(parents=True, exist_ok=True)

    def fetch(self):
        for name, expected in self.remotes.items():
            require(git(self.root, "remote", "get-url", "--all", name) == expected, f"{name} 拉取地址异常")
            push = git(self.root, "remote", "get-url", "--push", "--all", name)
            require(push == (expected if name == "origin" else "DISABLED"), f"{name} 推送地址异常")
            git(
                self.root,
                "fetch",
                "--no-tags",
                "--no-recurse-submodules",
                "--no-write-fetch-head",
                name,
                f"refs/heads/main:refs/remotes/{name}/main",
            )
        return tuple(rev(self.root, f"refs/remotes/{name}/main") for name in ("origin", "upstream"))

    def advance_local(self, target):
        root = self.root
        if rev(root, "refs/heads/main") == target:
            return "已同步"
        if (
            git(root, "branch", "--show-current") != "main"
            or git(root, "status", "--porcelain")
            or not contains(root, target, rev(root, "HEAD"))
        ):
            return "本地分支或工作区有变化，已保留原状"
        git(root, "merge", "--ff-only", "--no-autostash", "--no-overwrite-ignore", target)
        return "已快进"

    def prepare(self):
        ours, theirs = self.fetch()
        require(
            contains(self.root, ours, rev(self.root, "refs/heads/main")),
            "本地 main 有未发布提交，保留后请先处理",
        )
        if contains(self.root, ours, theirs):
            return {
                "status": "current",
                "origin": ours,
                "upstream": theirs,
                "local": self.advance_local(ours),
            }
        base = git(self.root, "merge-base", ours, theirs)
        key = dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f") + "-" + theirs[:8]
        folder = self.home / key
        folder.mkdir()
        backup, branch = "backup/pre-sync-" + ours[:12], "sync/" + key
        if not git(self.root, "branch", "--list", backup):
            git(self.root, "branch", "--no-track", backup, ours)
        require(rev(self.root, "refs/heads/" + backup) == ours, "备份引用不匹配")
        work = folder / "work"
        state = {
            "id": key,
            "branch": branch,
            "backup": backup,
            "origin": ours,
            "upstream": theirs,
            "base": base,
            "attempts": 0,
        }
        save(folder / "state.json", state)
        print(f"隔离目录 {work}", flush=True)
        git(self.root, "worktree", "add", "--no-track", "-b", branch, str(work), ours)
        git(work, "merge", "--no-commit", "--no-ff", "--no-autostash", theirs, allowed=(0, 1))
        require(rev(work, "MERGE_HEAD") == theirs, "未进入预期的合并状态")
        conflicts = resolve_readmes(work, base, ours, theirs)
        return dict(state, status="integrate", work=str(work), conflicts=conflicts)

    def snapshot(self, work, state):
        ours, theirs = state["origin"], state["upstream"]
        require(
            git(work, "branch", "--show-current") == state["branch"]
            and rev(work, "HEAD") == ours
            and rev(work, "MERGE_HEAD") == theirs,
            "合并分支或父提交已改变",
        )
        require(not git(work, "ls-files", "-u"), "尚有未解决的冲突")
        require(
            not git(work, "diff", "--name-only")
            and not git(work, "ls-files", "--others", "--exclude-standard"),
            "有未暂存或未跟踪的文件，请逐项检查",
        )
        tree = git(work, "write-tree")
        git(work, "diff", "--check", ours, tree, "--", "studio")
        changed = git(work, "diff", "--name-only", ours, tree, "--", "automation", ".github/workflows")
        require(not changed, "自动化或发布规则变动需要单独审核")
        custom = set(git(work, "diff", "--name-only", "--no-renames", state["base"], ours).splitlines())
        removed = set(
            git(work, "diff", "--name-only", "--no-renames", "--diff-filter=D", ours, tree).splitlines()
        )
        require(not custom.intersection(removed), f"检测到删除自定义文件 {sorted(custom & removed)}")
        for name in README:
            require(
                "](./studio/README.md)" in git(work, "show", f"{tree}:{name}"), f"工作台入口丢失 {name}"
            )
        return tree

    def publish(self, key):
        require(re.fullmatch(r"\d{8}-\d{6}-\d{6}-[a-f0-9]{8}", key), "同步编号无效")
        folder = self.home / key
        state = json.loads((folder / "state.json").read_text())
        work = folder / "work"
        ours, theirs = state["origin"], state["upstream"]
        report = (folder / "report.md").read_text().strip()
        require(report and state["id"] == key and state["attempts"] < 3, "缺少接入报告或已达到三轮测试上限")
        require(self.fetch() == (ours, theirs), "远端已变化，请基于最新版本重新开始")
        tree = self.snapshot(work, state)
        state["attempts"] += 1
        save(folder / "state.json", state)
        logs = folder / f"test-{state['attempts']}"
        logs.mkdir()
        checks(work, logs)
        require(self.snapshot(work, state) == tree, "测试期间内容发生变化")
        require(
            self.fetch() == (ours, theirs) and contains(self.root, ours, rev(self.root, "refs/heads/main")),
            "测试期间分支已变化，停止发布",
        )
        git(
            work,
            "commit",
            "-m",
            f"Sync Agent Sprite Forge {theirs[:12]} and integrate Studio updates",
            "-m",
            report,
        )
        commit = rev(work, "HEAD")
        require(
            rev(work, "HEAD^{tree}") == tree
            and git(work, "show", "-s", "--format=%P", commit) == f"{ours} {theirs}",
            "提交内容或父提交不匹配",
        )
        save(folder / "state.json", dict(state, candidate=commit))
        git(
            work,
            "push",
            "--no-follow-tags",
            "--recurse-submodules=no",
            "origin",
            f"{commit}:refs/heads/main",
        )
        require(
            git(self.root, "ls-remote", "origin", "refs/heads/main").split()[0] == commit,
            "推送后远端提交不匹配，请先核查远端",
        )
        result = dict(state, status="published", commit=commit, local=self.advance_local(commit))
        save(folder / "state.json", result)
        git(self.root, "worktree", "remove", str(work))
        if git(self.root, "branch", "--show-current") == "main" and rev(self.root, "HEAD") == commit:
            git(self.root, "branch", "-d", state["branch"])
        return result


def notify(reason, home):
    save(home / "last-failure.json", {"time": dt.datetime.now().astimezone().isoformat(), "reason": reason})
    subprocess.run(
        [
            "/usr/bin/osascript",
            "-e",
            "on run argv",
            "-e",
            'display notification (item 1 of argv) with title "美术工作台同步失败"',
            "-e",
            "end run",
            "--",
            reason[:170],
        ],
        check=True,
        timeout=20,
    )


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("prepare")
    commands.add_parser("verify")
    commands.add_parser("publish").add_argument("key")
    commands.add_parser("fail").add_argument("reason")
    args = parser.parse_args()
    os.environ.update(GIT_TERMINAL_PROMPT="0", FORGE_MAX_PAID_REQUESTS="0")
    sync = Sync(ROOT)
    if args.action == "fail":
        notify(args.reason, sync.home)
        return 1
    with (sync.home / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.action == "verify":
            checks(ROOT, sync.home)
            return 0
        result = sync.prepare() if args.action == "prepare" else sync.publish(args.key)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
