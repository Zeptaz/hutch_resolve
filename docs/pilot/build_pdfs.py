"""Build the pilot documents as PDFs: Markdown -> styled HTML -> headless Microsoft Edge (Chromium) print.

    python docs/pilot/figures.py
    python docs/pilot/build_pdfs.py            -> docs/pilot/out/*.pdf (and copies at the competition folder root)
"""

from __future__ import annotations

import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

import markdown

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
EDGE = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")]

CSS = """
@page { size: A4; margin: 18mm 16mm 18mm 16mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 10.5pt; line-height: 1.55; color: #1f2937; }
h1 { font-size: 21pt; color: #1e3a8a; border-bottom: 2px solid #1e3a8a; padding-bottom: 4px; margin-top: 0;
     page-break-before: always; }
h1.first { page-break-before: avoid; }
h2 { font-size: 14pt; color: #1e3a8a; margin-top: 20px; border-bottom: 1px solid #dbe4f0; padding-bottom: 2px; }
h3 { font-size: 11.5pt; color: #0f2c5c; margin-top: 14px; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 12px; font-size: 9.4pt; page-break-inside: avoid; table-layout: auto; }
td, th { overflow-wrap: anywhere; word-break: break-word; }
html, body { max-width: 100%; overflow-x: hidden; }
th { background: #e8eef8; text-align: left; }
th, td { border: 1px solid #cbd5e1; padding: 4px 6px; vertical-align: top; }
code { overflow-wrap: anywhere; word-break: break-all; font-family: Consolas, monospace; font-size: 8.8pt; background: #f3f4f6; padding: 0 2px; border-radius: 2px; }
pre { background: #f3f4f6; padding: 8px; border-radius: 4px; font-size: 8.4pt; white-space: pre-wrap; page-break-inside: avoid; }
blockquote { border-left: 4px solid #2563eb; background: #eff6ff; margin: 10px 0; padding: 6px 12px; }
img { max-width: 100%; display: block; margin: 8px auto; page-break-inside: avoid; }
.cover { text-align: center; padding-top: 70mm; page-break-after: always; }
.cover h1 { border: none; font-size: 28pt; page-break-before: avoid; }
.cover p { font-size: 12pt; color: #4b5563; }
.toc { page-break-after: always; } .toc li { margin: 2px 0; }
dl dt { font-weight: bold; margin-top: 6px; } dl dd { margin-left: 18px; }
.qa h3 { color: #7c2d12; }
"""


LIST_ITEM = re.compile(r"^(\s*)([-*]|\d+\.)\s")


def normalise_lists(text: str) -> str:
    """Python-Markdown needs a blank line before a list and 4-space nesting; GitHub style does not."""
    out: list[str] = []
    in_code = False
    for line in text.splitlines():
        if line.startswith("```"):
            in_code = not in_code
        match = None if in_code else LIST_ITEM.match(line)
        if match:
            indent = len(match.group(1))
            if indent:
                line = " " * (4 * ((indent + 1) // 2)) + line.lstrip()
            previous = out[-1] if out else ""
            if previous.strip() and not LIST_ITEM.match(previous) and not previous.startswith(" "):
                out.append("")
        out.append(line)
    return "\n".join(out)


def render(title: str, subtitle: str, files: list[Path], output: Path, toc: bool) -> None:
    md = markdown.Markdown(extensions=["tables", "fenced_code", "toc", "def_list", "attr_list", "sane_lists"])
    body = normalise_lists("\n\n".join(f.read_text(encoding="utf-8") for f in files))
    html_body = md.convert(body)
    html_body = html_body.replace("<h1", '<h1 class="first"', 1) if not toc else html_body
    html_body = re.sub(r'src="figures/', f'src="{(HERE / "figures").as_uri()}/', html_body)
    contents = ""
    if toc:
        items = "".join(f'<li><a href="#{t["id"]}">{t["name"]}</a></li>' for t in md.toc_tokens)
        contents = f'<div class="toc"><h2>Contents</h2><ol>{items}</ol></div>'
    today = dt.date.today().isoformat()
    html = (f"<!doctype html><html><head><meta charset='utf-8'><title>{title}</title><style>{CSS}</style></head><body>"
            f"<div class='cover'><h1>{title}</h1><p>{subtitle}</p><p>Team Zeptaz · {today}</p></div>"
            f"{contents}{html_body}</body></html>")
    html_path = output.with_suffix(".html")
    html_path.write_text(html, encoding="utf-8")
    edge = next((p for p in EDGE if p.exists()), None)
    if edge is None:
        sys.exit("Microsoft Edge not found; open the .html file and print to PDF instead")
    subprocess.run([str(edge), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    f"--print-to-pdf={output}", html_path.as_uri()], check=True, timeout=180,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print("built", output, f"{output.stat().st_size // 1024} KB")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    docs = [
        ("HUTCH Retail Hotline: Architecture and Pilot Proposal",
         "AI voice agent for the HUTCH retailer hotline · on-premises deployment", [HERE / "proposal.md"],
         OUT / "HUTCH_Retail_Hotline_Architecture_and_Pilot_Proposal.pdf", True),
        ("Retail Hotline Pilot: Integration Checklist", "What we need from HUTCH engineering",
         [HERE / "checklist.md"], OUT / "HUTCH_Retail_Hotline_Pilot_Integration_Checklist.pdf", False),
        ("HUTCH Resolve Retail Hotline: Study Guide",
         "Final architecture, every design decision, background knowledge and a question bank",
         sorted((HERE / "study").glob("*.md")), OUT / "HUTCH_Resolve_Pilot_Study_Guide.pdf", True),
    ]
    root = HERE.parents[2]
    for title, subtitle, files, output, toc in docs:
        if all(f.exists() for f in files) and files:
            render(title, subtitle, files, output, toc)
            shutil.copy(output, root / output.name)


if __name__ == "__main__":
    main()
