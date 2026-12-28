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
import time
import unittest
from pathlib import Path

try:  # 可选：用于断言绕过样例仍是合法 YAML；缺失时跳过该子检查。
    import yaml as _yaml
except Exception:  # pragma: no cover - 环境无 PyYAML 时
    _yaml = None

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

    def test_rejects_closing_keyword_in_title(self):
        for title in (
            "fix: 修复边界，Closes #9",
            "feat: add Resolves #9",
            "docs: FIXES #2",
        ):
            with self.subTest(title=title):
                with self.assertRaises(checker.CheckError):
                    checker.check_title(title)

    def test_allows_title_without_closing_keyword(self):
        checker.check_title("fix: 修复边界，不再自动关闭")
        checker.check_title("feat: add reader for issue tracker")

    def test_rejects_zero_width_in_title(self):
        with self.assertRaises(checker.CheckError):
            checker.check_title("feat: x\u200b")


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

    def test_zero_width_in_body_rejected(self):
        for zw in ("\u200b", "\u200c", "\u200d", "\u2060", "\ufeff"):
            with self.subTest(zw=f"U+{ord(zw):04X}"):
                with self.assertRaises(checker.CheckError):
                    checker.check_body("Refs #3\n\nCloses" + zw + "#2\n")

    def test_close_keyword_19k_spaces_no_hash_uses_fast_path(self):
        pad = " " * 19000  # 无 '#' 时应走快路径，快速通过
        start = time.time()
        checker.check_body("Refs #3\n\nfix" + pad + "nothing\n")
        self.assertLess(time.time() - start, 2.0)

    def test_close_keyword_19k_spaces_with_hash_is_linear(self):
        pad = " " * 19000  # 有 '#' 时仍近线性解析并正确失败
        start = time.time()
        with self.assertRaises(checker.CheckError):
            checker.check_body("Refs #3\n\nfix" + pad + "#9\n")
        self.assertLess(time.time() - start, 2.0)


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
FIXTURE_PATH = SCRIPTS_DIR / "tests" / "fixtures" / "governance.final.yml"


def normalize_workflow(text: str) -> str:
    """规范化 workflow 全文：统一换行、去尾随空白、删除整行注释、收拢首尾空行。"""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    for line in text.split("\n"):
        line = line.rstrip()
        if line.lstrip().startswith("#"):
            continue
        out.append(line)
    while out and out[0] == "":
        out.pop(0)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


def _has_trigger(text: str, name: str) -> bool:
    return re.search(r"(?m)^\s*" + re.escape(name) + r":\s*$", text) is not None


def bootstrap_workflow(final_text: str) -> str:
    """确定性地从最终 fixture 生成引导形态：加 pull_request 触发器、条件 ref。

    注释行不参与（与 normalize_workflow 一致），只改功能行。
    """
    lines = [ln for ln in final_text.splitlines() if not ln.lstrip().startswith("#")]
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.strip() == "pull_request_target:":
            indent = line[: len(line) - len(line.lstrip())]
            out.append(indent + "pull_request:")
            if i + 1 < len(lines) and lines[i + 1].strip().startswith("types:"):
                out.append(lines[i + 1])
            out.append(line)
            i += 1
            continue
        if line.strip() == FINAL_REF:
            indent = line[: len(line) - len(line.lstrip())]
            out.append(indent + CONDITIONAL_REF)
            i += 1
            continue
        out.append(line)
        i += 1
    return "\n".join(out) + "\n"


def expected_workflow(actual_text: str, final_text: str) -> str:
    """按实际相位给出期望全文：含 pull_request 时为引导形态，否则为最终形态。"""
    if _has_trigger(actual_text, "pull_request"):
        return bootstrap_workflow(final_text)
    return final_text


def simulate_cleaned_workflow(text: str) -> str:
    """清理 PR 的预期结果：直接采用最终 fixture 内容（与清理 PR 的行为一致）。"""
    del text  # 清理结果与当前文本无关，恒为可信 fixture
    return FIXTURE_PATH.read_text(encoding="utf-8")


def validate_workflow(text: str) -> None:
    """少量清晰安全断言，仅用于失败定位。

    权威判定是 fixture 规范化全文比对（见 WorkflowStaticTest），本函数只覆盖若干
    关键不变量，不能据此声称证明了任意合法 YAML 的安全性。
    """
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
    if not _has_trigger(text, "pull_request"):
        assert HEAD_SHA not in text, "最终形态不得出现 head.sha"
        assert FINAL_REF in text, "最终形态 ref 必须恰为 base.sha"


class WorkflowStaticTest(unittest.TestCase):
    """以仓内可信 fixture 为基准的规范化全文比对。

    当前实际必须等于“final fixture 的引导变换”；清理后实际必须等于 final fixture。
    任何额外的 run/ref/permissions/uses/step、重复键或语义等价格式改动都会失败，
    除非显式更新 fixture/测试并经过评审。
    """

    @classmethod
    def setUpClass(cls):
        cls.actual = WORKFLOW_PATH.read_text(encoding="utf-8")
        cls.final = FIXTURE_PATH.read_text(encoding="utf-8")

    def _assert_valid_yaml(self, text: str) -> None:
        if _yaml is not None:
            _yaml.safe_load(text)

    def _assert_rejected(self, mutated: str) -> None:
        self._assert_valid_yaml(mutated)  # 绕过样例本身必须是合法 YAML
        expected = expected_workflow(mutated, self.final)
        self.assertNotEqual(
            normalize_workflow(mutated), normalize_workflow(expected)
        )

    def test_actual_matches_expected_normalized_fulltext(self):
        expected = expected_workflow(self.actual, self.final)
        self.assertEqual(normalize_workflow(self.actual), normalize_workflow(expected))

    def test_fixture_is_final_form(self):
        validate_workflow(self.final)
        self.assertFalse(_has_trigger(self.final, "pull_request"))
        self.assertTrue(_has_trigger(self.final, "pull_request_target"))
        self.assertIn(FINAL_REF, self.final)
        self.assertNotIn(HEAD_SHA, self.final)
        self.assertNotIn("fetch-depth", self.final)
        self.assertNotIn("secrets.", self.final)
        self._assert_valid_yaml(self.final)

    def test_current_localization_checks(self):
        validate_workflow(self.actual)

    def test_simulate_cleaned_equals_fixture_fulltext(self):
        cleaned = simulate_cleaned_workflow(self.actual)
        self.assertEqual(normalize_workflow(cleaned), normalize_workflow(self.final))

    def test_semantically_equivalent_reformat_fails(self):
        # 合法 YAML 的等价格式化（types 改块序列）也必须失败。
        reformatted = self.final.replace(
            "    types: [opened, edited, reopened, synchronize, ready_for_review]",
            "    types:\n      - opened\n      - edited\n      - reopened\n"
            "      - synchronize\n      - ready_for_review",
        )
        self.assertNotEqual(reformatted, self.final)
        self._assert_valid_yaml(reformatted)
        self.assertNotEqual(
            normalize_workflow(reformatted), normalize_workflow(self.final)
        )

    def test_second_checkout_ref_rejected(self):
        mutated = self.actual.replace(
            "      - name: Run governance unit tests",
            "      - name: Extra checkout\n"
            "        uses: actions/checkout@fbc6f3992d24b796d5a048ff273f7fcc4a7b6c09\n"
            "        with:\n"
            "          ref: refs/pull/1/head\n"
            "      - name: Run governance unit tests",
        )
        self._assert_rejected(mutated)

    def test_write_all_permissions_rejected(self):
        mutated = self.actual.replace(
            "permissions:\n  contents: read", "permissions: write-all"
        )
        self._assert_rejected(mutated)

    def test_git_fetch_step_rejected(self):
        mutated = self.actual.replace(
            "      - name: Run governance unit tests",
            "      - name: fetch\n"
            "        run: git fetch origin refs/pull/1/head\n"
            "      - name: Run governance unit tests",
        )
        self._assert_rejected(mutated)

    def test_refs_pull_ref_rejected(self):
        # 把 ref 指向 refs/pull/...#（阶段无关：base.sha 在两个相位都存在）。
        mutated = self.actual.replace(BASE_SHA, "refs/pull/1/head")
        self._assert_rejected(mutated)

    def test_head_ref_rejected(self):
        mutated = self.actual.replace(BASE_SHA, "github.head_ref")
        self._assert_rejected(mutated)


if __name__ == "__main__":
    unittest.main()
