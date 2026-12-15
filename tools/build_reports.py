#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 docs/reports 下的 Markdown 报告渲染为 HTML 与 PDF。

依赖：
  - Python 包 markdown（pip install markdown）
  - 本机 Microsoft Edge（headless 模式渲染 mermaid 与打印 PDF）
  - mermaid.min.js：优先用 tools/.cache/mermaid.min.js（可用 curl 下载），
    没有时退回到 CDN；首次渲染出的 SVG 会缓存到 docs/reports/.tmp_mermaid_cache/

做法：每个 ```mermaid 代码块单独放进一个最小 HTML 页面，用 Edge headless 渲染后
取出 <svg>，再内联进报告 HTML，最后用 Edge --print-to-pdf 输出 PDF。
这样多个图表互不干扰，也避免 mermaid 同页渲染错乱的问题。

用法：python tools/build_reports.py
"""
from __future__ import annotations

import hashlib
import html
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
REPORTS = ROOT / "docs" / "reports"
TMP_DIR = REPORTS / ".tmp_render"
CACHE_DIR = REPORTS / ".tmp_mermaid_cache"
EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
MERMAID_LOCAL = ROOT / "tools" / ".cache" / "mermaid.min.js"
MERMAID_CDN = "https://cdn.jsdelivr.net/npm/mermaid@10/dist/mermaid.min.js"

MERMAID_RE = re.compile(r"```mermaid\s*\n(.*?)```", re.S)
MERMAID_INIT_JS = (
    "mermaid.initialize({ startOnLoad: false, theme: \"default\", securityLevel: \"loose\", "
    "flowchart: { htmlLabels: true, nodeSpacing: 26, rankSpacing: 30, padding: 6 }, "
    "themeVariables: { fontFamily: '\"Microsoft YaHei\", sans-serif', fontSize: \"13px\" } });\n"
    "mermaid.run({ querySelector: '.mermaid' });\n"
)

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
table code { white-space: nowrap; }
.nw { white-space: nowrap; }
img { display: block; max-width: 100%; max-height: 88mm; margin: 6pt auto; border: 1px solid #d0d7de; }
.diagram { text-align: center; margin: 8pt 0; page-break-inside: avoid; }
.diagram svg { width: auto !important; height: auto !important; max-width: 100% !important; max-height: 175mm !important; display: inline-block; }
.cover { text-align: center; padding-top: 26mm; }
.cover-title { font-size: 23pt; font-weight: 700; letter-spacing: 1px; margin-bottom: 24mm; }
.cover-table { margin: 0 auto; border: none; width: auto; font-size: 14pt; line-height: 2.2; }
.cover-table td { border: none; padding: 2px 6px; text-align: left; }
.cover-table td:first-child { text-align: right; white-space: nowrap; }
.cover-date { margin-top: 20mm; font-size: 13pt; }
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


def mermaid_script_url() -> str:
    if MERMAID_LOCAL.exists():
        return MERMAID_LOCAL.resolve().as_uri()
    return MERMAID_CDN


def render_mermaid_svg(code: str, index: int) -> str | None:
    """用 Edge 单独渲染一个 mermaid 图并返回内联 <svg>；带缓存与重试。"""
    key = hashlib.sha1(code.encode("utf-8")).hexdigest()[:16]
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached = CACHE_DIR / f"{key}.svg"
    if cached.exists() and cached.stat().st_size > 200:
        return cached.read_text(encoding="utf-8")

    TMP_DIR.mkdir(parents=True, exist_ok=True)
    page = TMP_DIR / f"mermaid_{index}.html"
    svg_url = mermaid_script_url()
    page.write_text(
        "<!DOCTYPE html><html><head><meta charset='utf-8'></head><body>"
        f"<pre class='mermaid'>{html.escape(code)}</pre>"
        f"<script src=\"{svg_url}\"></script>"
        f"<script>{MERMAID_INIT_JS}</script>"
        "</body></html>",
        encoding="utf-8",
    )

    for attempt in range(1, 4):
        out = TMP_DIR / f"mermaid_{index}_{attempt}.dom"
        try:
            with out.open("wb") as f:
                subprocess.run(
                    [str(EDGE), "--headless", "--disable-gpu", "--no-first-run", "--disable-extensions",
                     "--user-data-dir=" + str((TMP_DIR / f"edge_{index}_{attempt}").resolve()),
                     "--virtual-time-budget=8000", "--dump-dom", page.as_uri()],
                    stdout=f, stderr=subprocess.DEVNULL, timeout=45,
                )
        except subprocess.TimeoutExpired:
            continue
        dom = out.read_text(encoding="utf-8", errors="replace")
        start = dom.find("<svg", dom.find("class='mermaid'"))
        if start < 0:
            start = dom.find('<svg id="mermaid')
        if start < 0:
            continue
        end = dom.find("</pre>", start)
        if end < 0:
            end = len(dom)
        seg = dom[start:end]
        last = seg.rfind("</svg>")
        if last < 0:
            continue
        svg = seg[:last + 6]
        svg = re.sub(r"mermaid-\d+", f"mermaid-diagram-{index}", svg)
        cached.write_text(svg, encoding="utf-8")
        return svg
    return None


def md_to_html(md_text: str, title: str) -> str:
    md_text = inject_git_log(md_text)
    mermaid_blocks: list[str] = []

    def stash(match: re.Match) -> str:
        mermaid_blocks.append(match.group(1).strip())
        return f"\n\nMERMAIDBLOCK{len(mermaid_blocks) - 1}END\n\n"

    md_text = MERMAID_RE.sub(stash, md_text)
    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "toc", "sane_lists"])
    for i, block in enumerate(mermaid_blocks):
        svg = render_mermaid_svg(block, i + 1)
        replacement = (
            f'<div class="diagram">{svg}</div>'
            if svg is not None
            else '<pre class="mermaid">' + html.escape(block) + "</pre>"
        )
        body = body.replace(f"<p>MERMAIDBLOCK{i}END</p>", replacement)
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
    tmp_pdf = REPORTS / f".tmp_{name}.pdf"
    if tmp_pdf.exists():
        tmp_pdf.unlink()
    cmd = [
        str(EDGE),
        "--headless",
        "--disable-gpu",
        "--no-first-run",
        "--disable-extensions",
        "--user-data-dir=" + str((TMP_DIR / "edge_pdf").resolve()),
        "--no-pdf-header-footer",
        "--virtual-time-budget=10000",
        "--run-all-compositor-stages-before-draw",
        f"--print-to-pdf={tmp_pdf}",
        html_path.as_uri(),
    ]
    ok_pdf = False
    for attempt in range(1, 4):
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                                  errors="replace", timeout=90)
        except subprocess.TimeoutExpired:
            continue
        if tmp_pdf.exists() and tmp_pdf.stat().st_size > 10000:
            os.replace(tmp_pdf, pdf_path)
            ok_pdf = True
            break
        print(f"生成 PDF 失败（第 {attempt} 次）：{name}\n{proc.stderr[-400:]}")
    if not ok_pdf:
        print(f"生成失败，保留原有 PDF：{name}")
        return False
    print(f"已生成 {pdf_path}（{pdf_path.stat().st_size / 1024:.1f} KB）")
    return True


def main() -> int:
    ok = True
    names = sys.argv[1:] or ["任务分析及执行报告", "工程实现报告"]
    for name in names:
        if REPORTS.joinpath(f"{name}.md").exists():
            ok = build(name) and ok
    shutil.rmtree(TMP_DIR, ignore_errors=True)
    for tmp in REPORTS.glob(".tmp_*.html"):
        tmp.unlink(missing_ok=True)
    for tmp in REPORTS.glob(".tmp_*.pdf"):
        tmp.unlink(missing_ok=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
