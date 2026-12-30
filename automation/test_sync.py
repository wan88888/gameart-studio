"""Exercise real merge, staging, race and push behavior against disposable local remotes."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sync
from sync import git, rev


class SyncTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.remote = {}
        for name in ("origin", "upstream"):
            git(self.root, "init", "--bare", "-b", "main", name)
            self.remote[name] = str(self.root / name)
        self.repo = self.root / "studio"
        git(self.root, "init", "-b", "main", "studio")
        git(self.repo, "config", "user.name", "Offline Test")
        git(self.repo, "config", "user.email", "offline@example.invalid")
        for name, url in self.remote.items():
            git(self.repo, "remote", "add", name, url)
        git(self.repo, "remote", "set-url", "--push", "upstream", "DISABLED")
        (self.repo / ".gitignore").write_text(".tmp/\n")
        for name in sync.README:
            (self.repo / name).write_text("# Forge\n\nLanguages A\n")
        (self.repo / "tool.py").write_text("original\n")
        self.base = self.commit(self.repo)
        git(self.repo, "push", self.remote["upstream"], "main")
        git(self.root, "clone", self.remote["upstream"], "author")
        self.author = self.root / "author"
        for name in sync.README:
            (self.repo / name).write_text("# Forge\n\n[Studio](./studio/README.md)\n\nLanguages A\n")
        (self.repo / "studio").mkdir()
        (self.repo / "studio/user.txt").write_text("custom\n")
        (self.repo / "tool.py").write_text("user fix\n")
        self.ours = self.commit(self.repo)
        git(self.repo, "push", "origin", "main")
        self.sync = sync.Sync(self.repo, self.remote)

    def commit(self, path):
        git(path, "add", ".")
        git(path, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "sample")
        return rev(path, "HEAD")

    def update(self, conflict=False):
        for name in sync.README:
            (self.author / name).write_text("# Forge\n\nLanguages A B\n")
        (self.author / "new.txt").write_text("upstream\n")
        if conflict:
            (self.author / "tool.py").write_text("updated upstream\n")
        self.theirs = self.commit(self.author)
        git(self.author, "push", "origin", "main")
        run = self.sync.prepare()
        self.work = Path(run["work"])
        self.key = run["id"]
        (self.work.parent / "report.md").write_text("合并语言入口并保留工作台功能")
        return run

    def test_clean_merge_backup_and_noop(self):
        self.assertEqual(self.sync.prepare()["status"], "current")
        run = self.update()
        self.assertEqual(run["conflicts"], [])
        self.assertEqual(rev(self.repo, run["backup"]), self.ours)
        with patch("sync.checks") as check:
            result = self.sync.publish(self.key)
            check.assert_called_once()
        self.assertEqual(rev(self.repo, "HEAD"), result["commit"])
        self.assertEqual(rev(self.root / "origin", "main"), result["commit"])
        self.assertEqual(rev(self.repo, "HEAD^2"), self.theirs)
        self.assertEqual(git(self.repo, "show", "HEAD:tool.py"), "user fix")
        for name in sync.README:
            self.assertEqual(
                (self.repo / name).read_text(), "# Forge\n\n[Studio](./studio/README.md)\n\nLanguages A B\n"
            )
        self.assertFalse(self.work.exists())
        self.assertEqual(self.sync.prepare()["status"], "current")

    def test_conflict_review_and_dirty_checkout(self):
        (self.repo / "tool.py").write_text("unfinished work")
        run = self.update(True)
        self.assertEqual(run["conflicts"], ["tool.py"])
        with patch("sync.checks") as check:
            with self.assertRaisesRegex(RuntimeError, "冲突"):
                self.sync.publish(self.key)
            check.assert_not_called()
            (self.work / "tool.py").write_text("user fix\nupdated upstream\n")
            git(self.work, "add", "tool.py")
            result = self.sync.publish(self.key)
        self.assertEqual((self.repo / "tool.py").read_text(), "unfinished work")
        self.assertEqual(rev(self.repo, "HEAD"), self.ours)
        self.assertEqual(rev(self.root / "origin", "main"), result["commit"])

    def test_failure_limit_preserves_candidate(self):
        self.update()
        with patch("sync.checks", side_effect=RuntimeError("未通过")) as check:
            for _ in range(3):
                with self.assertRaisesRegex(RuntimeError, "未通过"):
                    self.sync.publish(self.key)
            with self.assertRaisesRegex(RuntimeError, "上限"):
                self.sync.publish(self.key)
            self.assertEqual(check.call_count, 3)
        self.assertTrue(self.work.exists())
        self.assertEqual(rev(self.root / "origin", "main"), self.ours)
        self.assertEqual(rev(self.repo, "HEAD"), self.ours)

    def test_protect_custom_files_and_tested_tree(self):
        self.update()
        git(self.work, "rm", "studio/user.txt")
        with self.assertRaisesRegex(RuntimeError, "自定义文件"):
            self.sync.publish(self.key)
        git(self.work, "restore", "--source=HEAD", "--staged", "--worktree", "studio/user.txt")

        def edit_during_tests(work, logs):
            (work / "tool.py").write_text("untested")
            git(work, "add", "tool.py")

        with (
            patch("sync.checks", side_effect=edit_during_tests),
            self.assertRaisesRegex(RuntimeError, "内容发生变化"),
        ):
            self.sync.publish(self.key)
        self.assertEqual(rev(self.root / "origin", "main"), self.ours)

    def test_remote_race_blocks_push(self):
        self.update()

        def advance(work, logs):
            git(self.root, "clone", self.remote["origin"], "other")
            other = self.root / "other"
            (other / "extra").write_text("other developer")
            self.commit(other)
            git(other, "push", "origin", "main")

        with patch("sync.checks", side_effect=advance), self.assertRaisesRegex(RuntimeError, "分支已变化"):
            self.sync.publish(self.key)
        self.assertEqual(rev(self.root / "origin", "main"), rev(self.root / "other", "HEAD"))
        self.assertEqual(rev(self.repo, "HEAD"), self.ours)

    def test_unpublished_local_and_wrong_url(self):
        (self.repo / "draft").write_text("private")
        self.commit(self.repo)
        with self.assertRaisesRegex(RuntimeError, "未发布"):
            self.sync.prepare()
        git(self.repo, "remote", "set-url", "--push", "origin", self.remote["upstream"])
        with self.assertRaisesRegex(RuntimeError, "推送地址"):
            self.sync.prepare()

    def test_failure_report(self):
        with patch.object(subprocess, "run") as post:
            sync.notify('模拟冲突 "变量"', self.sync.home)
        self.assertEqual(post.call_args.args[0][-1], '模拟冲突 "变量"')
        # Compile the actual AppleScript without displaying a spurious alert.
        script = post.call_args.args[0][1:-2]
        subprocess.run(["/usr/bin/osacompile", "-o", self.root / "notice.scpt", *script], check=True)
        self.assertEqual(
            json.loads((self.sync.home / "last-failure.json").read_text())["reason"], '模拟冲突 "变量"'
        )

    def test_unreviewed_control_changes_are_blocked(self):
        self.update()
        (self.work / "automation").mkdir()
        (self.work / "automation/sync.py").write_text("unexpected")
        git(self.work, "add", "automation/sync.py")
        with patch("sync.checks") as check, self.assertRaisesRegex(RuntimeError, "单独审核"):
            self.sync.publish(self.key)
        check.assert_not_called()
        self.assertEqual(rev(self.root / "origin", "main"), self.ours)


class CompatibilityTests(unittest.TestCase):
    def test_flat_palette(self):
        code = """import sys, numpy as np
sys.path.insert(0, 'skills/generate2dsprite/scripts')
import key_poses
pixels = np.tile([21, 45, 82], (64, 1))
np.testing.assert_array_equal(key_poses.measured_palette(pixels, 8), [[21, 45, 82]])"""
        subprocess.run([sync.FORGE, "-c", code], cwd=sync.ROOT, check=True)
