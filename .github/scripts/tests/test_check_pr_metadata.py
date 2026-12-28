"""check_pr_metadata 的回归测试。

覆盖最近一次治理审计中复现的绕过与健壮性问题：
- workflow 自身被改写以绕过门禁（通过静态断言 target 事件与 base checkout 约束）；
- 正文段落/列表/引用块中的关闭关键词绕过“唯一主引用”；
- 大小写、畸形编号、注释前后可见前缀、未闭合容器、info string、行内代码；
- 空白标题/scope、CRLF、损坏/缺失事件、shell/控制字符、超长输入、locale 一致性。
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SCRIPTS_DIR.parents[1]
CHECKER_PATH = SCRIPTS_DIR / "check_pr_metadata.py"
WORKFLOW_PATH = REPO_ROOT / ".github" / "workflows" / "governance.yml"

_spec = importlib.util.spec_from_file_location("check_pr_metadata", CHECKER_PATH)
assert _spec is not None and _spec.loader is not None
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)


class TitleTest(unittest.TestCase):
    def test_accepts_conventional_commit(self):
        for title in (
            "feat: 新增功能",
            "fix(parser): 修正边界",
            "chore(governance)!: 破坏性调整",
            "docs: update readme",
        ):
            with self.subTest(title=title):
                checker.check_title(title)  # 不应抛出

    def test_rejects_blank_title(self):
        with self.assertRaises(checker.CheckError):
            checker.check_title("")

    def test_rejects_blank_scope(self):
        for title in ("feat(): x", "feat(   ): x", "feat(\t): x"):
            with self.subTest(title=title):
                with self.assertRaises(checker.CheckError):
                    checker.check_title(title)

    def test_rejects_blank_description(self):
        for title in ("feat:", "feat:   ", "feat: \t"):
            with self.subTest(title=title):
                with self.assertRaises(checker.CheckError):
                    checker.check_title(title)

    def test_rejects_unknown_type(self):
        with self.assertRaises(checker.CheckError):
            checker.check_title("feature: x")


class MainReferenceTest(unittest.TestCase):
    def test_accepts_single_refs(self):
        checker.check_body("说明\n\nRefs #3\n")

    def test_accepts_single_closes(self):
        checker.check_body("说明\n\nCloses #42\n")

    def test_accepts_trailing_spaces(self):
        checker.check_body("Refs #3   \n")

    def test_rejects_missing_reference(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("只有说明，没有主引用\n")

    def test_rejects_two_references(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #3\n\nCloses #4\n")

    def test_rejects_leading_zero(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("Closes #03\n")

    def test_rejects_zero(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #0\n")

    def test_rejects_negative(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #-1\n")

    def test_rejects_non_ascii_digit(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #٣\n")

    def test_rejects_indented_reference(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("说明\n\n    Refs #3\n")


class P2ClosingKeywordTest(unittest.TestCase):
    """段落/列表/引用块中的关闭关键词必须失败（审计复现）。"""

    def test_paragraph_close_keyword(self):
        body = "Refs #3\n\n这段话会 Closes #9 该 Issue。\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_list_close_keyword(self):
        body = "Refs #3\n\n- Fixes #9\n- 其他\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_blockquote_close_keyword(self):
        body = "Refs #3\n\n> Resolves #9\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_case_insensitive_variants(self):
        for kw in ("closes", "CLOSED", "Fixes", "fix", "RESOLVED", "resolves"):
            with self.subTest(keyword=kw):
                body = f"Refs #3\n\nnote {kw} #9\n"
                with self.assertRaises(checker.CheckError):
                    checker.check_body(body)

    def test_indented_paragraph_keyword(self):
        body = "Refs #3\n\n  Closes #9\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_extra_main_reference_of_close_keyword_fails(self):
        body = "Refs #3\n\nCloses #9\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_close_keyword_in_comment_ignored(self):
        body = "Refs #3\n\n<!-- Closes #9 只是示例 -->\n"
        checker.check_body(body)

    def test_close_keyword_in_fence_ignored(self):
        body = "Refs #3\n\n```text\nCloses #9\n```\n"
        checker.check_body(body)

    def test_close_keyword_in_indented_code_ignored(self):
        body = "Refs #3\n\n    Closes #9\n"
        checker.check_body(body)

    def test_close_keyword_in_inline_code_ignored(self):
        body = "Refs #3\n\n示例 `Closes #9` 不算\n"
        checker.check_body(body)


class ContainerAndCommentTest(unittest.TestCase):
    def test_comment_before_ref_counts(self):
        # 注释无可见前缀时，其后的顶格引用仍是有效主引用。
        checker.check_body("<!-- note -->Refs #3\n")

    def test_visible_prefix_blocks_reference(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("foo <!-- note --> Refs #3\n")

    def test_unclosed_comment_fails(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #3\n<!-- 未闭合\n")

    def test_wrong_comment_close_fails(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #3\n<!-- x --!> y\n")

    def test_unclosed_fence_fails(self):
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #3\n```\ncode\n")

    def test_backtick_fence_with_backtick_info_not_fence(self):
        # info string 含反引号时按 GFM 不是围栏；其后的 Refs 会被当作可见文本。
        body = "```foo`bar\nRefs #3\n"
        # 首行不是围栏，第二行 Refs #3 成为主引用；没有未闭合围栏。
        checker.check_body(body)

    def test_closed_fence_then_reference(self):
        checker.check_body("```\ncode Closes #9\n```\n\nRefs #3\n")

    def test_unmatched_inline_backtick_literal(self):
        # 未闭合的单反引号按字面保留，不吞掉后面的主引用。
        checker.check_body("a ` b\nRefs #3\n")

    def test_tilde_fence(self):
        checker.check_body("Refs #3\n~~~\nCloses #9\n~~~\n")


class EventParsingTest(unittest.TestCase):
    def _write(self, tmpdir, content):
        path = Path(tmpdir) / "event.json"
        path.write_text(content, encoding="utf-8")
        return str(path)

    def test_valid_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                tmp, json.dumps({"pull_request": {"title": "feat: x", "body": "Refs #3"}})
            )
            title, body = checker.load_payload(path)
            self.assertEqual(title, "feat: x")
            self.assertEqual(body, "Refs #3")

    def test_null_body_becomes_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, json.dumps({"pull_request": {"title": "feat: x", "body": None}}))
            _, body = checker.load_payload(path)
            self.assertEqual(body, "")

    def test_missing_event_path(self):
        with self.assertRaises(checker.CheckError):
            checker.load_payload(None)

    def test_missing_file(self):
        with self.assertRaises(checker.CheckError):
            checker.load_payload("/nonexistent/event.json")

    def test_corrupt_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "{not json")
            with self.assertRaises(checker.CheckError):
                checker.load_payload(path)

    def test_top_level_not_object(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "[]")
            with self.assertRaises(checker.CheckError):
                checker.load_payload(path)

    def test_missing_pull_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "{}")
            with self.assertRaises(checker.CheckError):
                checker.load_payload(path)

    def test_title_wrong_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, json.dumps({"pull_request": {"title": 1, "body": ""}}))
            with self.assertRaises(checker.CheckError):
                checker.load_payload(path)

    def test_body_wrong_type(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, json.dumps({"pull_request": {"title": "feat: x", "body": [1]}}))
            with self.assertRaises(checker.CheckError):
                checker.load_payload(path)


class RobustnessTest(unittest.TestCase):
    def test_crlf_body(self):
        checker.check_body("说明\r\n\r\nRefs #3\r\n")

    def test_shell_control_characters_are_data(self):
        marker = Path(tempfile.gettempdir()) / "gkb_pwned_marker"
        if marker.exists():
            marker.unlink()
        body = f"Refs #3\n\n备注 $(touch {marker}) 与 \x1b[31m 控制字符\n"
        checker.check_body(body)  # 应通过且不执行任何命令
        self.assertFalse(marker.exists(), "检查器不得执行正文中的 shell 片段")

    def test_overlong_body(self):
        body = "Refs #3\n" + "a" * (checker.MAX_BODY_CHARS + 1)
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_overlong_line(self):
        body = "Refs #3\n" + "a" * (checker.MAX_LINE_CHARS + 1) + "\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)


class EndToEndAndLocaleTest(unittest.TestCase):
    def _run(self, event_content, env_extra):
        with tempfile.TemporaryDirectory() as tmp:
            event = Path(tmp) / "event.json"
            event.write_text(event_content, encoding="utf-8")
            env = dict(os.environ)
            env["GITHUB_EVENT_PATH"] = str(event)
            env.update(env_extra)
            return subprocess.run(
                [sys.executable, "-I", str(CHECKER_PATH)],
                capture_output=True,
                text=True,
                env=env,
                check=False,
            )

    def test_exit_zero_on_valid(self):
        event = json.dumps({"pull_request": {"title": "feat: x", "body": "Refs #3"}})
        result = self._run(event, {})
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_exit_one_on_bypass(self):
        event = json.dumps(
            {"pull_request": {"title": "feat: x", "body": "Refs #3\n\nCloses #9"}}
        )
        result = self._run(event, {})
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::", result.stderr)

    def test_locale_invariance(self):
        base_event = json.dumps({"pull_request": {"title": "feat: x", "body": "Refs #3\n# 说明"}})
        bypass_event = json.dumps(
            {"pull_request": {"title": "feat: x", "body": "Refs #3\n\n> FIXES #9"}}
        )
        for event, expected in ((base_event, 0), (bypass_event, 1)):
            results = []
            for loc in ("C", "C.UTF-8", "en_US.UTF-8", "POSIX"):
                results.append(self._run(event, {"LC_ALL": loc, "LANG": loc}))
            codes = {r.returncode for r in results}
            self.assertEqual(codes, {expected})
            self.assertEqual(len({r.stdout for r in results}), 1)
            self.assertEqual(len({r.stderr for r in results}), 1)


class WorkflowStaticTest(unittest.TestCase):
    """静态断言两阶段迁移结构，防止后续误改。

    - ``pull_request_target`` 必须在，且其 checkout 永远走 base 提交；
    - ``pull_request`` 只作为迁移临时通道存在，并有临时/迁移/引导说明；
    - 条件 ref 表达式只允许 target→base、pull_request→head 这一种形状；
    - 不允许出现无条件 checkout head 的写法。
    """

    CONDITIONAL_REF = (
        "ref: ${{ github.event_name == 'pull_request_target' "
        "&& github.event.pull_request.base.sha "
        "|| github.event.pull_request.head.sha }}"
    )

    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW_PATH.read_text(encoding="utf-8")
        cls.lines = cls.text.splitlines()

    def test_uses_pull_request_target(self):
        self.assertIn("pull_request_target:", self.text)

    def test_pull_request_is_documented_temporary_channel(self):
        # pull_request 触发器存在，但没有裸的 `pull_request:` 之外的安全声明时，
        # 必须由注释说明它是迁移临时通道、合并后删除。
        self.assertIn("pull_request:", self.text)
        for token in ("临时", "迁移", "引导"):
            self.assertIn(token, self.text, f"缺少对 pull_request 临时迁移通道的说明：{token}")

    def test_target_always_checks_out_base(self):
        # 条件表达式：target 分支必须落在 base.sha 上。
        self.assertIn(
            "github.event_name == 'pull_request_target' "
            "&& github.event.pull_request.base.sha",
            self.text,
        )

    def test_head_checkout_only_inside_conditional(self):
        # 条件 ref 必须精确等于 target→base / pull_request→head 的唯一形状。
        self.assertIn(self.CONDITIONAL_REF, self.text)
        # head.sha 只允许出现在这一条带事件守卫的 ref 表达式里，且只出现一次。
        self.assertEqual(self.text.count("github.event.pull_request.head.sha"), 1)

    def test_no_unconditional_head_checkout(self):
        # 不允许把 head.sha 直接写进 ref（缺少 target 守卫）。
        self.assertNotIn("ref: ${{ github.event.pull_request.head.sha }}", self.text)
        # 只允许一个 checkout 步骤，避免绕过条件再检出 head。
        self.assertEqual(self.text.count("uses: actions/checkout@"), 1)

    def test_checkout_pinned_to_full_sha_and_no_credentials(self):
        self.assertIn("persist-credentials: false", self.text)
        self.assertRegex(
            self.text,
            r"uses:\s*actions/checkout@[0-9a-f]{40}(?:\s|$)",
        )

    def test_job_named_governance(self):
        self.assertIn("name: governance", self.text)

    def test_permissions_read_only(self):
        self.assertIn("contents: read", self.text)

    def test_unit_tests_run_before_check(self):
        tests_at = self.text.find("unittest discover")
        check_at = self.text.find("check_pr_metadata.py")
        self.assertNotEqual(tests_at, -1)
        self.assertNotEqual(check_at, -1)
        self.assertLess(tests_at, check_at)


if __name__ == "__main__":
    unittest.main()
