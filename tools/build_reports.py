#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 docs/reports 下的 Markdown 报告渲染为 HTML 与 PDF。

依赖：
  - Python 包 markdown（pip install markdown）
  - 本机 Microsoft Edge（headless 模式打印 PDF）
  - mermaid 通过 CDN 在 Edge 中渲染（网络可用时）；离线时 mermaid 代码会原样显示为代码块

用法：python tools/build_reports.py
"""
from __future__ import annotations

import html
import re
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "docs" / "reports"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")

MERMAID_RE = re.compile(r"```mermaid\s*\n(.*?)```", re.S)

CSS = r"""
@page { size: A4; margin: 18mm 16mm 16mm 16mm; @bottom-center { content: counter(page) " / " counter(pages); font-size: 8.5pt; color: #777; } }
* { box-sizing: border-box; }
body {
  font-family: "Microsoft YaHei", "SimSun", "PingFang SC", "Noto Sans CJK SC", sans-serif;
  font-size: 10.5pt; line-height: 1.75; color: #1f2328; margin: 0;
}
h1 { font-size: 20pt; text-align: center; margin: 0 0 14pt; letter-spacing: 1px; }
h2 { font-size: 14.5pt; margin: 18pt 0 8pt; padding-bottom: 3pt; border-bottom: 1.2pt solid #444; page-break-after: avoid; }
h3 { font-size: 12pt; margin: 13pt 0 6pt; page-break-after: avoid; }
h4 { font-size: 11pt; margin: 10pt 0 4pt; page-break-after: avoid; }
p { margin: 4pt 0; text-indent: 2em; }
p:has(img) { text-indent: 0; text-align: center; }
ul, ol { margin: 4pt 0 4pt 1.4em; padding-left: 1.2em; }
li { margin: 2pt 0; }
li p { text-indent: 0; margin: 2pt 0; }
strong { font-weight: 700; }
code { font-family: Consolas, "Courier New", monospace; font-size: 8.8pt; background: #f2f3f5; padding: 1px 4px; border-radius: 3px; word-break: break-word; }
pre { background: #f6f8fa; border: 1px solid #d8dee4; border-radius: 5px; padding: 8px 10px; font-size: 8.4pt; line-height: 1.45; white-space: pre-wrap; word-break: break-all; margin: 7pt 0; }
pre code { background: none; padding: 0; font-size: inherit; word-break: break-all; }
table { border-collapse: collapse; width: 100%; margin: 8pt 0; font-size: 9.4pt; line-height: 1.55; }
th, td { border: 1px solid #8c959f; padding: 4px 6px; vertical-align: top; text-align: left; }
th { background: #f0f2f5; }
tr { page-break-inside: avoid; }
img { display: block; max-width: 100%; max-height: 88mm; margin: 6pt auto; border: 1px solid #d0d7de; }
pre.mermaid { background: #fff; border: none; text-align: center; font-family: inherit; font-size: 10pt; page-break-inside: auto; }
pre.mermaid svg { width: auto !important; height: auto !important; max-width: 100% !important; max-height: 180mm !important; display: inline-block; }
.cover { text-align: center; padding-top: 26mm; }
.cover-title { font-size: 23pt; font-weight: 700; letter-spacing: 1px; margin-bottom: 24mm; }
.cover-table { margin: 0 auto; border: none; width: auto; font-size: 14pt; line-height: 2.2; }
.cover-table td { border: none; padding: 2px 6px; text-align: left; }
.cover-table td:first-child { text-align: right; white-space: nowrap; }
.cover-date { margin-top: 20mm; font-size: 13pt; }
.cover-abstract { text-align: left; margin-top: 14mm; font-size: 9.8pt; line-height: 1.7; }
.cover-abstract p { text-indent: 2em; margin: 4pt 0; }
.page-break { page-break-after: always; height: 0; }
blockquote { border-left: 3px solid #bbb; margin: 6pt 0; padding: 2px 10px; color: #555; background: #fafafa; }
"""

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{title}</title>
<base href="{base_href}">
<style>{css}</style>
<script type="module">
import mermaid from "https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.esm.min.mjs";
mermaid.initialize({{ startOnLoad: true, theme: "default", securityLevel: "loose", flowchart: {{ htmlLabels: true, nodeSpacing: 26, rankSpacing: 30, padding: 6 }}, themeVariables: {{ fontFamily: '"Microsoft YaHei", sans-serif', fontSize: "13px" }} }});
</script>
</head>
<body>
{body}
</body>
</html>
"""


def inject_git_log(md_text: str) -> str:
    log_path = ROOT / "log.txt"
    if "<!-- GIT_LOG_PLACEHOLDER -->" not in md_text:
        return md_text
    log_text = log_path.read_text(encoding="utf-8").strip()
    block = "```bash\n" + log_text + "\n```"
    return md_text.replace("<!-- GIT_LOG_PLACEHOLDER -->", block)


def fix_image_paths(md_text: str) -> str:
    # 报告中写 screenshots/xxx.png，实际文件在 docs/screenshots/
    return md_text.replace("](screenshots/", "](../screenshots/")


def md_to_html(md_text: str, title: str) -> str:
    md_text = inject_git_log(md_text)
    md_text = md_text.replace("](screenshots/", "](../screenshots/")
    # 先把 mermaid 代码块换成占位符，转换后再还原成 pre.mermaid
    mermaid_blocks: list[str] = []

    def stash(match: re.Match) -> str:
        mermaid_blocks.append(html.escape(match.group(1).strip()))
        return f"\n\nMERMAIDBLOCK{len(mermaid_blocks) - 1}END\n\n"

    md_text = MERMAID_RE.sub(stash, md_text)
    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "toc", "sane_lists"])
    for i, block in enumerate(mermaid_blocks):
        body = body.replace(f"<p>MERMAIDBLOCK{i}END</p>", f'<pre class="mermaid">{block}</pre>')
    base_href = REPORTS.as_uri() + "/"
    return HTML_TEMPLATE.format(title=title, base_href=base_href, css=CSS, body=body)


def build(name: str) -> bool:
    md_path = REPORTS / f"{name}.md"
    if not md_path.exists():
        print(f"缺少 Markdown：{md_path}")
        return False
    md_text = md_path.read_text(encoding="utf-8")
    injected = inject_git_log(md_text)
    if injected != md_text:
        md_path.write_text(injected, encoding="utf-8")
        md_text = injected
    html_text = md_to_html(md_text, name)
    html_path = REPORTS / f".tmp_{name}.html"
    html_path.write_text(html_text, encoding="utf-8")
    pdf_path = REPORTS / f"{name}.pdf"
    if pdf_path.exists():
        pdf_path.unlink()
    cmd = [
        str(EDGE),
        "--headless",
        "--disable-gpu",
        "--no-pdf-header-footer",
        "--virtual-time-budget=25000",
        "--run-all-compositor-stages-before-draw",
        f"--print-to-pdf={pdf_path}",
        html_path.as_uri(),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    if not pdf_path.exists():
        print(f"生成失败：{name}\n{proc.stderr[-800:]}")
        return False
    print(f"已生成 {pdf_path}（{pdf_path.stat().st_size / 1024:.1f} KB）")
    return True


def main() -> int:
    # 任务分析报告中直接写入当前 git 日志（如已存在占位符）
    ok = True
    for name in ("任务分析及执行报告", "工程实现报告"):
        if REPORTS.joinpath(f"{name}.md").exists():
            ok = build(name) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
