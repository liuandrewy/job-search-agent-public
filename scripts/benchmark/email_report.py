"""Send benchmark comparison reports as a styled HTML email via Resend.

Reads markdown reports from benchmarks/reports/, converts to HTML, and
sends a digest email using the existing send_email infrastructure.

Usage:
    python -m scripts.benchmark.email_report
    python -m scripts.benchmark.email_report --to someone@example.com
"""

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
REPORTS_DIR = PROJECT_ROOT / "benchmarks" / "reports"

sys.path.insert(0, str(PROJECT_ROOT))
from scripts.send_email import send_email  # noqa: E402


# ---------------------------------------------------------------------------
# Markdown-to-HTML conversion (lightweight, no external deps)
# ---------------------------------------------------------------------------

def _md_table_to_html(lines: list[str]) -> str:
    """Convert a markdown table (list of lines) to an HTML table."""
    if len(lines) < 2:
        return ""
    # Parse header
    headers = [c.strip() for c in lines[0].strip().strip("|").split("|")]
    # Skip separator line (lines[1])
    rows = []
    for line in lines[2:]:
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)

    html = '<table>\n<tr>'
    for h in headers:
        html += f'<th>{h}</th>'
    html += '</tr>\n'
    for row in rows:
        html += '<tr>'
        for cell in row:
            html += f'<td>{cell}</td>'
        html += '</tr>\n'
    html += '</table>\n'
    return html


def md_to_html(md: str) -> str:
    """Convert simple markdown to HTML (headings, tables, lists, paragraphs)."""
    lines = md.split("\n")
    html_parts = []
    i = 0

    while i < len(lines):
        line = lines[i]

        # Headings
        if line.startswith("### "):
            html_parts.append(f"<h3>{line[4:]}</h3>")
            i += 1
            continue
        if line.startswith("## "):
            html_parts.append(f"<h2>{line[3:]}</h2>")
            i += 1
            continue
        if line.startswith("# "):
            html_parts.append(f"<h1>{line[2:]}</h1>")
            i += 1
            continue

        # Tables: collect consecutive lines starting with |
        if line.strip().startswith("|"):
            table_lines = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_lines.append(lines[i])
                i += 1
            html_parts.append(_md_table_to_html(table_lines))
            continue

        # Unordered list items
        if re.match(r"^\s*[-*]\s", line):
            list_items = []
            while i < len(lines) and re.match(r"^\s*[-*]\s", lines[i]):
                item = re.sub(r"^\s*[-*]\s+", "", lines[i])
                list_items.append(f"<li>{item}</li>")
                i += 1
            html_parts.append("<ul>" + "".join(list_items) + "</ul>")
            continue

        # Blank line
        if not line.strip():
            i += 1
            continue

        # Regular paragraph
        html_parts.append(f"<p>{line}</p>")
        i += 1

    return "\n".join(html_parts)


# ---------------------------------------------------------------------------
# Email builder
# ---------------------------------------------------------------------------

REPORT_FILES = [
    ("overall_summary.md", "Overall Summary"),
    ("scoring_comparison.md", "Scoring"),
    ("assessment_comparison.md", "Assessment"),
    ("cover_letter_comparison.md", "Cover Letters"),
    ("pref_extraction_comparison.md", "Preference Extraction"),
]

EMAIL_CSS = """
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #1a1a1a; line-height: 1.6; max-width: 900px; margin: 0 auto; padding: 20px; }
h1 { color: #111; border-bottom: 2px solid #2563eb; padding-bottom: 8px; font-size: 22px; }
h2 { color: #2563eb; margin-top: 32px; font-size: 18px; border-bottom: 1px solid #e5e7eb; padding-bottom: 4px; }
h3 { color: #374151; margin-top: 20px; font-size: 15px; }
table { border-collapse: collapse; width: 100%; margin: 12px 0; }
th { background: #2563eb; color: white; text-align: left; padding: 6px 10px; font-size: 12px; }
td { padding: 6px 10px; border-bottom: 1px solid #e5e7eb; font-size: 12px; vertical-align: top; }
tr:nth-child(even) { background: #f9fafb; }
ul { margin: 8px 0; padding-left: 20px; }
li { font-size: 13px; margin: 2px 0; }
p { font-size: 13px; margin: 6px 0; }
.section-divider { border: none; border-top: 2px solid #e5e7eb; margin: 32px 0; }
.footer { font-size: 11px; color: #9ca3af; margin-top: 40px; border-top: 1px solid #e5e7eb; padding-top: 12px; }
"""


def build_email_html() -> str:
    """Build the full HTML email from report markdown files."""
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    sections = []
    reports_found = 0

    for filename, label in REPORT_FILES:
        path = REPORTS_DIR / filename
        if not path.exists():
            sections.append(f'<p style="color: #dc2626;">Report not found: {filename}</p>')
            continue
        reports_found += 1
        md = path.read_text(encoding="utf-8")
        html_content = md_to_html(md)
        sections.append(html_content)
        sections.append('<hr class="section-divider">')

    if reports_found == 0:
        print("ERROR: No report files found in benchmarks/reports/")
        print("Run `python -m scripts.benchmark.compare --task all` first.")
        sys.exit(1)

    body = "\n".join(sections)

    return f"""<html>
<head>
<style>
{EMAIL_CSS}
</style>
</head>
<body>
<h1>LLM Benchmark Report</h1>
<p>Comparison of 6 models across 4 tasks: scoring, assessment, cover letters, and preference extraction.</p>
{body}
<div class="footer">
  Generated by Job Search Pipeline benchmark suite &mdash; {now}<br>
  Models: Claude Opus, Claude Sonnet, Gemini Flash, Gemini Pro, GPT-5 Nano, GPT-5 Mini
</div>
</body>
</html>"""


def main():
    parser = argparse.ArgumentParser(description="Email benchmark comparison reports")
    parser.add_argument(
        "--to",
        default="your@email.com",
        help="Recipient email address (default: your@email.com)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build the email HTML and save to file instead of sending",
    )
    args = parser.parse_args()

    html = build_email_html()

    if args.dry_run:
        out_path = REPORTS_DIR / "email_preview.html"
        out_path.write_text(html, encoding="utf-8")
        print(f"Email preview saved to {out_path}")
        return

    subject = f"LLM Benchmark Report — {datetime.now(timezone.utc).strftime('%Y-%m-%d')}"
    send_email(to=args.to, subject=subject, body_html=html)


if __name__ == "__main__":
    main()
