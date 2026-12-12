#!/usr/bin/env python3
"""Render a Markdown file into a self-contained RTL HTML page.

    python3 render_doc.py input.md output.html "عنوان الصفحة"
"""

from __future__ import annotations

import html
import pathlib
import sys

import markdown

PAGE = """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<style>
:root {{
  --bg: #0b0f16; --panel: #111826; --line: #22304a;
  --fg: #e6edf7; --muted: #93a4bd; --accent: #4f7cff; --accent2: #22d3ee;
  --code-bg: #0d1420;
}}
* {{ box-sizing: border-box; }}
body {{
  margin: 0; background: var(--bg); color: var(--fg);
  font-family: "Segoe UI", "Noto Sans Arabic", system-ui, sans-serif;
  line-height: 1.85; font-size: 16px;
}}
main {{ max-width: 980px; margin: 0 auto; padding: 32px 20px 96px; }}
header {{
  border-bottom: 1px solid var(--line); margin-bottom: 28px; padding-bottom: 16px;
  display: flex; flex-wrap: wrap; gap: 12px; align-items: center; justify-content: space-between;
}}
header h1 {{ font-size: 20px; margin: 0; }}
header a {{
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  color: #06101f; text-decoration: none; font-weight: 700;
  padding: 9px 16px; border-radius: 10px; font-size: 14px;
}}
h1, h2, h3, h4 {{ line-height: 1.4; margin-top: 2em; }}
h2 {{ border-right: 4px solid var(--accent); padding-right: 12px; font-size: 22px; }}
h3 {{ color: var(--accent2); font-size: 18px; }}
h4 {{ color: var(--muted); font-size: 16px; }}
a {{ color: var(--accent2); }}
p, li {{ color: #d5dfee; }}
code {{
  background: var(--code-bg); border: 1px solid var(--line); border-radius: 6px;
  padding: 1px 6px; font-size: 13.5px; direction: ltr; display: inline-block;
  font-family: "JetBrains Mono", Consolas, monospace;
}}
pre {{
  background: var(--code-bg); border: 1px solid var(--line); border-radius: 12px;
  padding: 16px; overflow-x: auto; direction: ltr; text-align: left;
}}
pre code {{ background: none; border: 0; padding: 0; display: block; line-height: 1.6; }}
blockquote {{
  margin: 18px 0; padding: 12px 18px; border-right: 4px solid var(--accent2);
  background: #0e1725; border-radius: 8px; color: #cfe0f5;
}}
table {{ width: 100%; border-collapse: collapse; margin: 18px 0; font-size: 14.5px; }}
th, td {{ border: 1px solid var(--line); padding: 9px 12px; text-align: right; }}
th {{ background: #16203a; }}
tr:nth-child(even) td {{ background: #0e1626; }}
hr {{ border: 0; border-top: 1px solid var(--line); margin: 36px 0; }}
ul, ol {{ padding-right: 26px; }}
</style>
</head>
<body>
<main>
<header>
  <h1>{title}</h1>
  <a href="{download}">تحميل نسخة Markdown</a>
</header>
{body}
</main>
</body>
</html>
"""


def main() -> None:
    src = pathlib.Path(sys.argv[1])
    dst = pathlib.Path(sys.argv[2])
    title = sys.argv[3] if len(sys.argv) > 3 else src.stem

    body = markdown.markdown(
        src.read_text(encoding="utf-8"),
        extensions=["fenced_code", "tables", "toc", "sane_lists"],
    )
    dst.write_text(
        PAGE.format(title=html.escape(title), download=html.escape(src.name), body=body),
        encoding="utf-8",
    )
    print(f"{dst} ({dst.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
