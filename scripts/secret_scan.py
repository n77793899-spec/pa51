# -*- coding: utf-8 -*-
"""密钥与隐私扫描（零第三方依赖，供 CI 与发布前使用）。

检查项：
  1. 被 git 跟踪的文件里不能出现真实 API Key / Token / 私钥
  2. 不能出现中国 18 位身份证号
  3. 不能出现带 Windows 用户名的绝对路径（`C:\\Users\\<某人>\\...`）
  4. `.env` / `*.sqlite` / `*.db` / `*.wav` 不应被 git 跟踪

用法：python scripts/secret_scan.py
退出码：发现问题为 1，否则为 0。
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = Path(__file__).resolve()

# 明显的占位符 / 示例值，不算命中
PLACEHOLDERS = {
    "ollama", "none", "null", "true", "false", "your_api_key", "changeme",
    "example", "dummy", "placeholder", "xxxxx", "todo", "replace_me",
}

TEXT_SUFFIX = {".py", ".md", ".txt", ".json", ".jsonl", ".yml", ".yaml",
                ".toml", ".cfg", ".ini", ".example", ".ps1", ".sh", ".ipynb",
                ".csv", ".gitignore", ".env"}

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI / DeepSeek 风格密钥", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}")),
    ("AWS access key id", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}")),
    ("私钥块", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")),
    ("中国 18 位身份证号", re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")),
    # 只匹配真实的用户目录，排除文档里用来举例的 `C:\Users\...`
    ("带用户名的 Windows 绝对路径",
     re.compile(r"[A-Za-z]:\\Users\\(?!\.{3})[^\\\s\"']+")),
]

# 形如 KEY / TOKEN / PASSWORD = <长字面量> 的赋值。
# 值只允许字母数字下划线连字符，避免把 `os.environ.get(...)` 这类代码误判成密钥。
ASSIGN_RE = re.compile(
    r"(?i)\b(api[_-]?key|access[_-]?key|secret[_-]?key|auth[_-]?token|"
    r"password|passwd|credential)\b\s*[=:]\s*[\"']?([A-Za-z0-9_\-]{12,})"
)

# 不该被跟踪的文件
BANNED_TRACKED = (".env",)
BANNED_SUFFIX = (".sqlite", ".db", ".wav")


def tracked_files() -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "-C", str(ROOT), "ls-files"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60,
        )
        if out.returncode == 0 and out.stdout.strip():
            return [ROOT / line for line in out.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        pass
    # 退路：直接遍历（跳过 .git 与 __pycache__）
    files = []
    for p in ROOT.rglob("*"):
        if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts:
            files.append(p)
    return files


def is_texty(path: Path) -> bool:
    if path.name in (".gitignore", ".env"):
        return True
    if path.suffix.lower() in TEXT_SUFFIX:
        return True
    return path.suffix == ""


# 规则自检样本：(文本, 是否应当命中, 说明)
# 扫描器自己失灵比扫出误报更危险，所以每次运行前先用这组样本验证规则仍然有效。
SELF_TEST_CASES: list[tuple[str, bool, str]] = [
    ('API_KEY = "sk-abcdefghijklmnopqrstuvwxyz012345"', True, "OpenAI/DeepSeek 风格密钥"),
    ("GITHUB_TOKEN=ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", True, "GitHub token"),
    ("AKIAIOSFODNN7EXAMPLE", True, "AWS access key id"),
    ("AIzaSyA1234567890abcdefghijklmnopqrstuvw", True, "Google API key"),
    ("-----BEGIN RSA PRIVATE KEY-----", True, "私钥块"),
    ("身份证 440305199003071234", True, "中国 18 位身份证号"),
    ('path = r"C:\\Users\\someone\\AppData"', True, "带用户名的 Windows 绝对路径"),
    ("api_key = os.environ.get(", False, "代码表达式不该误报"),
    ("C:\\Users\\...  是文档里写的示例", False, "文档示例不该误报"),
    ("PA51_LLM_API_KEY=ollama", False, "占位值不该误报"),
    ("your_api_key_here", False, "your_ 前缀不该误报"),
]


def run_self_test() -> tuple[bool, list[str]]:
    """验证规则仍然既能抓到真问题，又不会误报。"""
    problems: list[str] = []
    for text, should_hit, label in SELF_TEST_CASES:
        hits = [label2 for label2, pat in PATTERNS if pat.search(text)]
        if ASSIGN_RE.search(text):
            hits.append("硬编码赋值")
        got = bool(hits)
        if got != should_hit:
            problems.append(f"自检失败：{label}（期望命中={should_hit}，实际={got}）")
    return (not problems), problems


def main() -> int:
    print("== 密钥与隐私扫描 ==")

    ok, problems = run_self_test()
    if not ok:
        for p in problems:
            print(f"[FAIL] {p}")
        print(f"\n扫描完成：FAIL={len(problems)}（规则自检未通过，扫描结果不可信）")
        return 1
    print(f"[ OK ] 规则自检通过（{len(SELF_TEST_CASES)} 组样本，既不漏报也不误报）")

    files = tracked_files()
    print(f"跟踪文件：{len(files)} 个")

    findings: list[str] = []
    scanned = 0

    for path in files:
        try:
            rel = path.relative_to(ROOT)
        except ValueError:
            continue
        name = rel.name

        if name in BANNED_TRACKED:
            findings.append(f"[FAIL] {rel}: 不应被 git 跟踪")
            continue
        if rel.suffix.lower() in BANNED_SUFFIX:
            findings.append(f"[FAIL] {rel}: {rel.suffix} 含本地运行数据，不应被 git 跟踪")
            continue

        if path.resolve() == SELF:
            continue  # 扫描脚本本身含规则字面量
        if not path.exists() or not path.is_file() or not is_texty(path):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        scanned += 1

        for label, pat in PATTERNS:
            for m in pat.finditer(text):
                line_no = text.count("\n", 0, m.start()) + 1
                findings.append(f"[FAIL] {rel}:{line_no}: {label} —— {m.group(0)[:60]}")

        for m in ASSIGN_RE.finditer(text):
            value = m.group(2).strip()
            if value.lower() in PLACEHOLDERS:
                continue
            if value.startswith(("<", "{", "$", "%")) or "${" in value:
                continue
            if "example" in value.lower() or "your_" in value.lower():
                continue
            line_no = text.count("\n", 0, m.start()) + 1
            findings.append(
                f"[FAIL] {rel}:{line_no}: 疑似硬编码密钥（{m.group(1)}）—— {value[:40]}"
            )

    print(f"文本文件实际扫描：{scanned} 个")
    if findings:
        print()
        for f in findings:
            print(f)
        print(f"\n扫描完成：FAIL={len(findings)}")
        return 1

    print("[ OK ] 未发现硬编码密钥、身份证号或带用户名的绝对路径")
    print("[ OK ] .env / *.sqlite / *.db / *.wav 均未被 git 跟踪")
    print("\n扫描完成：FAIL=0")
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    sys.exit(main())
