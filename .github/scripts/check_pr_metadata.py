#!/usr/bin/env python3
"""PR 治理检查器（Python 3 标准库实现）。

只读取 GITHUB_EVENT_PATH 指向的事件 JSON，校验 PR 标题与正文的格式约定：

1. 标题符合 Conventional Commits，scope 与描述不得为空白。
2. 正文恰好包含一条顶格、未缩进的独立主引用 ``Refs #N`` 或 ``Closes #N``。
3. 除该主引用外，任何可见文本位置出现 GitHub 关闭关键词（close/fix/resolve
   各种时态）指向 ``#数字`` 都视为失败。

设计约束（与文档保持一致）：
- fail closed：事件缺失、JSON 损坏、字段类型错误、超长输入一律失败。
- 只按原始行首做确定性识别，不做完整 Markdown 容器解析。
- 不依赖宿主 locale：所有正则使用显式字符类，ASCII 数字用 ``[0-9]``。
- 近线性解析：逐行推进，不反复切片整行。
- 只校验格式，不校验 Issue 是否存在，也不读取任何令牌或网络资源。
"""

from __future__ import annotations

import json
import os
import re
import sys

# 明确的输入上限，超限时给出清晰错误，避免异常输入拖垮检查或造成非线性耗时。
MAX_BODY_CHARS = 65536
MAX_LINE_CHARS = 20000

# Conventional Commits 标题。scope 若存在必须含至少一个非空白、非括号字符；
# 冒号后必须有至少一个空白与一个非空白描述字符。
TITLE_RE = re.compile(
    r"^(?:feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)"
    r"(?:\((?=[^()\r\n]*[^()\s])[^()\r\n]+\))?"
    r"!?:[ \t]+\S.*$"
)

# 规范主引用：顶格、规范大小写、ASCII 正整数、行尾仅允许空白。
VALID_REF_RE = re.compile(r"^(?:Refs|Closes) #[1-9][0-9]*[ \t]*$")

# 行首畸形候选：大小写不敏感的 Refs/Closes，后接空白、#、: 或行尾。
CANDIDATE_RE = re.compile(
    r"^(?:[Rr][Ee][Ff][Ss]|[Cc][Ll][Oo][Ss][Ee][Ss])(?:[ \t#:]|$)"
)

# GitHub 关闭关键词指向 #数字（大小写不敏感）。close/closes/closed、
# fix/fixes/fixed、resolve/resolves/resolved。分隔符允许任意 Unicode 空白
# （含 NBSP、U+3000 等）与可选冒号，用单一线性形式 (?:[^\S\r\n]|:)* 表达，
# 避免相邻星号回溯；调用处另有“无 # 快路径”，不依赖宿主 locale。
CLOSE_KEYWORD_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_])"
    r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"
    r"(?![A-Za-z0-9_])"
    r"(?:[^\S\r\n]|:)*#[0-9]+"
)

# 零宽/方向控制等可疑 Unicode 字符：作为损坏或可疑元数据 fail closed，
# 防止借助不可见字符隐藏关闭关键词（如 Closes<ZWSP>#2）。
SUSPICIOUS_UNICODE = "\u200b\u200c\u200d\u2060\ufeff"

# 围栏开标记：0-3 空格缩进，3 个及以上反引号或波浪号，随后为 info string。
FENCE_OPEN_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")


class CheckError(Exception):
    """治理检查失败，携带面向维护者的错误说明。"""


def _strip_inline(line: str, in_comment: bool) -> tuple[str, bool]:
    """剥离 HTML 注释与成对行内代码，返回可见文本与注释状态。

    - HTML 注释内容整体从可见文本中移除（前后可见前缀保留）。
    - 成对反引号行内代码跨度替换为占位 ``x``。
    - 未闭合的反引号按字面保留。
    - 注释中出现 ``--!>`` 且早于合法 ``-->``（或缺少 ``-->``）时失败。
    """
    visible: list[str] = []
    n = len(line)
    i = 0
    while True:
        if in_comment:
            end = line.find("-->", i)
            wrong = line.find("--!>", i)
            if wrong != -1 and (end == -1 or wrong < end):
                raise CheckError("PR 正文包含错误闭合的 HTML 注释（--!>）")
            if end == -1:
                return "".join(visible), True
            i = end + 3
            in_comment = False
            continue

        comment_at = line.find("<!--", i)
        tick_at = line.find("`", i)
        if comment_at != -1 and (tick_at == -1 or comment_at < tick_at):
            visible.append(line[i:comment_at])
            i = comment_at + 4
            in_comment = True
            continue

        if tick_at != -1:
            j = tick_at
            while j < n and line[j] == "`":
                j += 1
            opening_len = j - tick_at
            visible.append(line[i:tick_at])
            # 查找长度完全相同的闭合反引号序列。
            k = j
            close_end = -1
            while True:
                nb = line.find("`", k)
                if nb == -1:
                    break
                m = nb
                while m < n and line[m] == "`":
                    m += 1
                if m - nb == opening_len:
                    close_end = m
                    break
                k = m
            if close_end != -1:
                visible.append("x")
                i = close_end
                continue
            # 未闭合的行内代码：反引号按字面保留。
            visible.append(line[tick_at:j])
            i = j
            continue

        visible.append(line[i:])
        return "".join(visible), False


def _fence_close_re(fence_char: str, fence_len: int) -> re.Pattern[str]:
    # GFM：闭合围栏长度须大于等于开启长度，且其后只允许空白。
    return re.compile(
        r"^ {0,3}" + re.escape(fence_char) + "{" + str(fence_len) + r",}[ \t\v\f]*$"
    )


def _ensure_valid_unicode(value: str, field: str) -> None:
    """拒绝包含未配对代理项或零宽/可疑字符的字符串。"""
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise CheckError(f"{field} 包含未配对的代理项（非法 Unicode）：{exc}") from None
    for ch in SUSPICIOUS_UNICODE:
        if ch in value:
            raise CheckError(
                f"{field} 包含零宽/可疑 Unicode 字符 U+{ord(ch):04X}，按损坏元数据处理"
            )


def check_title(title: str) -> None:
    """校验标题；失败时抛出 CheckError。"""
    if not isinstance(title, str) or title == "":
        raise CheckError("PR 标题缺失或为空")
    _ensure_valid_unicode(title, "PR 标题")
    if not TITLE_RE.match(title):
        raise CheckError(
            "PR 标题必须符合 Conventional Commits；scope 若存在须含非空白字符，"
            "冒号后须有非空白描述"
        )
    # 标题同样不得夹带指向 #N 的关闭关键词（可能被合并流程解析）。
    if "#" in title and CLOSE_KEYWORD_RE.search(title):
        raise CheckError(
            "PR 标题不得包含指向 #数字 的关闭关键词（close/fix/resolve 各时态）"
        )


def check_body(body: str) -> None:
    """校验正文主引用与关闭关键词；失败时抛出 CheckError。"""
    _ensure_valid_unicode(body, "PR 正文")
    if len(body) > MAX_BODY_CHARS:
        raise CheckError(
            f"PR 正文超过长度上限 {MAX_BODY_CHARS} 字符（实际 {len(body)}）"
        )

    in_comment = False
    in_fence = False
    fence_char = ""
    fence_len = 0
    fence_close_re: re.Pattern[str] | None = None
    valid_ref_count = 0
    malformed_ref_count = 0

    for raw in body.split("\n"):
        line = raw[:-1] if raw.endswith("\r") else raw
        if len(line) > MAX_LINE_CHARS:
            raise CheckError(
                f"PR 正文存在超过单行上限 {MAX_LINE_CHARS} 字符的行"
            )

        if in_fence:
            assert fence_close_re is not None
            if fence_close_re.match(line):
                in_fence = False
                fence_close_re = None
            continue

        if not in_comment:
            m = FENCE_OPEN_RE.match(line)
            if m:
                marker = m.group(2)
                info = m.group(3)
                # 反引号围栏的 info string 含反引号时按 GFM 不视为围栏。
                if not (marker[0] == "`" and "`" in info):
                    fence_char = marker[0]
                    fence_len = len(marker)
                    fence_close_re = _fence_close_re(fence_char, fence_len)
                    in_fence = True
                    continue

        # 说明：缩进/列表续行也参与关闭关键词扫描（fail-closed）。仅 HTML 注释、
        # fenced code、成对行内代码中的示例被豁免；缩进代码示例不保证豁免。
        # 主引用与畸形候选仍要求顶格（正则以行首锚定），缩进行不会计入主引用。
        visible, in_comment = _strip_inline(line, in_comment)

        if VALID_REF_RE.match(visible):
            # 规范主引用：计入计数，并豁免后续关闭关键词扫描。
            valid_ref_count += 1
            continue

        if CANDIDATE_RE.match(visible):
            malformed_ref_count += 1

        # 无 # 快路径：任何关闭关键词匹配都必须出现 '#'，避免对长行做无谓正则扫描。
        if "#" in visible and CLOSE_KEYWORD_RE.search(visible):
            raise CheckError(
                "PR 正文在普通段落/列表/引用块等可见文本中包含 GitHub 关闭关键词"
                "（close/fix/resolve 指向 #数字）；唯一主引用之外不允许出现"
            )

    if in_comment:
        raise CheckError("PR 正文包含未闭合的 HTML 注释")
    if in_fence:
        raise CheckError("PR 正文包含未闭合的代码围栏")
    if malformed_ref_count:
        raise CheckError(
            "PR 正文包含畸形的独立主引用候选；合法主引用仅接受规范大小写 "
            "Refs #N 或 Closes #N"
        )
    if valid_ref_count != 1:
        raise CheckError(
            f"PR 正文必须恰好包含一条顶格独立主引用行；当前计数为 {valid_ref_count}"
        )


def load_payload(event_path: str | None) -> tuple[str, str]:
    """从事件文件读取并校验 (title, body)，全部 fail closed。"""
    if not event_path:
        raise CheckError("缺少 GITHUB_EVENT_PATH 环境变量")
    try:
        with open(event_path, "r", encoding="utf-8") as handle:
            raw = handle.read()
    except FileNotFoundError:
        raise CheckError(f"无法读取事件文件：{event_path}") from None
    except UnicodeDecodeError as exc:
        raise CheckError(f"事件文件不是合法 UTF-8：{event_path}（{exc}）") from None
    except OSError as exc:
        raise CheckError(f"无法读取事件文件：{event_path}（{exc}）") from None

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CheckError(f"事件 JSON 解析失败：{exc}") from None

    if not isinstance(data, dict):
        raise CheckError("事件 JSON 顶层不是对象")
    pr = data.get("pull_request")
    if not isinstance(pr, dict):
        raise CheckError("事件缺少合法的 pull_request 对象")

    title = pr.get("title")
    if not isinstance(title, str):
        raise CheckError("pull_request.title 缺失或类型错误")
    _ensure_valid_unicode(title, "pull_request.title")

    body = pr.get("body")
    if body is None:
        body = ""
    elif not isinstance(body, str):
        raise CheckError("pull_request.body 类型错误，应为字符串或 null")
    _ensure_valid_unicode(body, "pull_request.body")

    return title, body


def main(argv: list[str] | None = None) -> int:
    del argv  # 不使用命令行参数，事件路径只来自环境变量。
    try:
        title, body = load_payload(os.environ.get("GITHUB_EVENT_PATH"))
        check_title(title)
        check_body(body)
    except CheckError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    print("governance: PR 标题与主引用格式校验通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
