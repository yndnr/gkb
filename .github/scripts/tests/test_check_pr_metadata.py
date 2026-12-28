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
import re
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

    def test_close_keyword_in_indented_line_fails(self):
        # fail-closed：缩进/列表续行也扫描关闭关键词；缩进代码示例不保证豁免。
        body = "Refs #3\n\n    Closes #9\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_tab_indented_close_keyword_fails(self):
        body = "Refs #3\n\n\tFixes #9\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_indented_inline_code_example_ignored(self):
        # 行内代码（即使缩进）仍豁免；主引用在别处顶格。
        body = "Refs #3\n\n    `Closes #9` 示例\n"
        checker.check_body(body)

    def test_close_keyword_in_inline_code_ignored(self):
        body = "Refs #3\n\n示例 `Closes #9` 不算\n"
        checker.check_body(body)

    def test_unicode_nbsp_separator_fails(self):
        body = "Refs #3\n\nCloses\u00a0#2\n"
        with self.assertRaises(checker.CheckError):
            checker.check_body(body)

    def test_unicode_ideographic_space_separator_fails(self):
        body = "Refs #3\n\nCloses\u3000#2\n"
        with self.assertRaises(checker.CheckError):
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

    def test_longer_close_fence_ok(self):
        # GFM：闭合围栏长度可大于开启长度。
        checker.check_body("Refs #3\n```\nCloses #9\n`````\n")

    def test_shorter_close_fence_fails(self):
        # 闭合长度小于开启长度不算闭合，围栏未闭合应失败。
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #3\n`````\nCloses #9\n```\n")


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

    def test_invalid_utf8_file_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "event.json"
            path.write_bytes(b'{"pull_request": {"title": "feat: \xff\xfe", "body": ""}}')
            with self.assertRaises(checker.CheckError) as ctx:
                checker.load_payload(str(path))
            self.assertIn("UTF-8", str(ctx.exception))

    def test_lone_surrogate_title_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                tmp,
                json.dumps({"pull_request": {"title": "feat: \ud800", "body": "Refs #3"}}),
            )
            with self.assertRaises(checker.CheckError):
                checker.load_payload(path)

    def test_lone_surrogate_body_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(
                tmp,
                json.dumps({"pull_request": {"title": "feat: x", "body": "Refs #3\udfff"}}),
            )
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


TARGET_GUARD = "github.event_name == 'pull_request_target'"
BASE_SHA = "github.event.pull_request.base.sha"
HEAD_SHA = "github.event.pull_request.head.sha"
CONDITIONAL_REF = "ref: ${{ " + TARGET_GUARD + " && " + BASE_SHA + " || " + HEAD_SHA + " }}"
FINAL_REF = "ref: ${{ " + BASE_SHA + " }}"


def _has_trigger(text: str, name: str) -> bool:
    return re.search(r"(?m)^\s*" + re.escape(name) + r":\s*$", text) is not None


def validate_workflow(text: str) -> None:
    """相位安全的工作流不变量校验；任一不满足即抛 AssertionError。

    同一 helper 同时适用于：
    - 引导阶段（同时声明 pull_request 与 pull_request_target，唯一条件 head 检出）；
    - 最终形态（仅 pull_request_target，ref 恰为 base.sha，全文无 head.sha）。
    """
    # 两阶段共同不变量
    assert "contents: read" in text, "缺少 contents: read 权限"
    assert re.search(r"(?m)^\s*name:\s*governance\s*$", text), "job/check 名必须为 governance"
    assert "runs-on:" in text and "timeout-minutes:" in text, "缺少 runs-on/timeout-minutes"
    assert text.count("uses: actions/checkout@") == 1, "只允许一个 checkout 步骤"
    assert re.search(
        r"uses:\s*actions/checkout@[0-9a-f]{40}(?:\s|$)", text
    ), "checkout 必须固定完整 40 位 SHA"
    assert "persist-credentials: false" in text, "checkout 必须 persist-credentials: false"
    assert "secrets." not in text, "不得引用 secrets"
    tests_at = text.find("unittest discover")
    check_at = text.find("check_pr_metadata.py")
    assert tests_at != -1 and check_at != -1 and tests_at < check_at, "单测必须先于元数据检查运行"

    assert _has_trigger(text, "pull_request_target"), "必须存在 pull_request_target 触发器"
    has_pr = _has_trigger(text, "pull_request")
    head_count = text.count(HEAD_SHA)

    if has_pr:
        # 引导阶段：唯一条件 head 检出，且 target 守卫 base。
        for token in ("临时", "迁移", "引导"):
            assert token in text, f"pull_request 存在时必须说明其为临时迁移通道：缺少 {token}"
        assert CONDITIONAL_REF in text, "引导阶段 ref 必须为 target→base / pull_request→head 的条件表达式"
        assert head_count >= 1, "引导阶段应存在条件 head 检出"
        assert ("ref: ${{ " + HEAD_SHA + " }}") not in text, "不得出现无事件守卫的裸 head ref"
        for line in text.splitlines():
            if HEAD_SHA in line or BASE_SHA in line:
                assert TARGET_GUARD in line, f"sha 引用缺少事件守卫：{line.strip()}"
    else:
        # 最终形态：ref 恰为 base.sha，全文无 head.sha。
        assert head_count == 0, "最终形态不得出现 github.event.pull_request.head.sha"
        assert FINAL_REF in text, "最终形态 ref 必须恰为 base.sha"


def simulate_cleaned_workflow(text: str) -> str:
    """从引导阶段 workflow 构造最终 target-only 形态。

    只做清理 PR 预期会做的事：删除 pull_request 触发器及其 types 子行、
    删除临时/迁移/引导相关注释、把条件 ref 改回纯 base.sha。
    用于证明后续清理 PR 无需再改测试。
    """
    out: list[str] = []
    skip_types = False
    drop_tokens = ("临时", "迁移", "引导", "两阶段", "head 提交", "base 提交")
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "pull_request:":
            skip_types = True
            continue
        if skip_types:
            if stripped.startswith("types:"):
                skip_types = False
                continue
            skip_types = False
        if any(token in line for token in drop_tokens):
            continue
        if CONDITIONAL_REF in line:
            out.append(
                line.replace(
                    "${{ " + TARGET_GUARD + " && " + BASE_SHA + " || " + HEAD_SHA + " }}",
                    "${{ " + BASE_SHA + " }}",
                )
            )
            continue
        out.append(line)
    return "\n".join(out) + "\n"


class WorkflowStaticTest(unittest.TestCase):
    """相位安全的工作流不变量测试。

    当前（引导阶段）与模拟清理后的最终形态都必须满足同一组不变量，
    因此后续清理 PR 只删触发器、改 ref、更新文档，不需要再改本测试。
    """

    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW_PATH.read_text(encoding="utf-8")

    def test_current_workflow_satisfies_invariants(self):
        validate_workflow(self.text)

    def test_target_path_uses_base_sha(self):
        self.assertIn(BASE_SHA, self.text)

    def test_simulated_cleanup_satisfies_invariants(self):
        validate_workflow(simulate_cleaned_workflow(self.text))

    def test_simulated_cleanup_is_target_only(self):
        cleaned = simulate_cleaned_workflow(self.text)
        self.assertFalse(_has_trigger(cleaned, "pull_request"), "清理后不应再有 pull_request 触发器")
        self.assertNotIn(HEAD_SHA, cleaned, "清理后不得出现 head.sha")
        self.assertIn(FINAL_REF, cleaned, "清理后 ref 应恰为 base.sha")
        self.assertTrue(_has_trigger(cleaned, "pull_request_target"))

    def test_both_phases_share_helper(self):
        # 同一 helper 对当前与模拟清理后的文本都成立。
        validate_workflow(self.text)
        validate_workflow(simulate_cleaned_workflow(self.text))

    def test_ready_for_review_enabled_on_all_triggers(self):
        type_lines = [ln for ln in self.text.splitlines() if ln.strip().startswith("types:")]
        self.assertTrue(type_lines, "应存在 types 行")
        for line in type_lines:
            self.assertIn("ready_for_review", line, f"触发器缺少 ready_for_review：{line.strip()}")


if __name__ == "__main__":
    unittest.main()
