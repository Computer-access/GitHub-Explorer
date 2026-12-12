# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""A small Markdown to HTML converter, enough for README files and issue text.

Headings become real headings, so NVDA's browse mode can jump with H.
No NVDA or wx imports.
"""

import html
import re


def _link(match):
    label, target = match.group(1), match.group(2)
    # Only web and page-internal links; never javascript: or file: addresses.
    if '"' not in target and (re.match(r"https?://", target) or target.startswith("#")):
        return f'<a href="{target}">{label}</a>'
    return label


def _inline(text):
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)[^)]*\)", r"[image: \1]", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)\s]+)[^)]*\)", _link, text)
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: f"<strong>{m.group(1) or m.group(2)}</strong>", text)
    text = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<em>\1</em>", text)
    text = re.sub(r"~~(.+?)~~", r"<del>\1</del>", text)
    # bare web addresses become links; a quote ends the address, so it cannot leave the href (2.9.0)
    text = re.sub(r"(?<![\"'>=])(https?://[^\s<\"']+)", r'<a href="\1">\1</a>', text)
    return text


def toHtml(source):
    out = []
    lines = source.replace("\r\n", "\n").split("\n")
    paragraph = []
    lists = []  # (indent, tag)
    i = 0

    def flush():
        if paragraph:
            out.append("<p>" + _inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    def closeLists(indent=-1):
        while lists and lists[-1][0] > indent:
            out.append(f"</li></{lists.pop()[1]}>")

    while i < len(lines):
        line = lines[i].rstrip()
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if stripped.startswith(("```", "~~~")):
            flush()
            closeLists()
            fence = stripped[:3]
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith(fence):
                code.append(lines[i])
                i += 1
            out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
            i += 1
            continue
        if not stripped:
            flush()
            i += 1
            continue
        heading = re.match(r"(#{1,6})\s+(.*?)\s*#*$", stripped)
        listMatch = re.match(r"([*+-]|\d+[.)])\s+(\[[ xX]\]\s+)?(.*)", stripped)
        if heading:
            flush()
            closeLists()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
        elif re.fullmatch(r"([-*_])(\s*\1){2,}", stripped):
            flush()
            closeLists()
            out.append("<hr>")
        elif stripped.startswith(">"):
            flush()
            closeLists()
            quote = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote.append(lines[i].strip()[1:].strip())
                i += 1
            out.append("<blockquote>" + toHtml("\n".join(quote)) + "</blockquote>")
            continue
        elif stripped.startswith("|"):
            flush()
            closeLists()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            out.append("<table>")
            for n, row in enumerate(rows):
                if n == 1 and all(re.fullmatch(r":?-+:?", c) for c in row if c):
                    continue
                tag = "th" if n == 0 else "td"
                out.append("<tr>" + "".join(f"<{tag}>{_inline(c)}</{tag}>" for c in row) + "</tr>")
            out.append("</table>")
            continue
        elif listMatch:
            flush()
            tag = "ol" if listMatch.group(1)[0].isdigit() else "ul"
            if lists and lists[-1][0] > indent:
                closeLists(indent)
            if lists and lists[-1][0] == indent:
                out.append("</li>")
            else:
                out.append(f"<{tag}>")
                lists.append((indent, tag))
            box = listMatch.group(2)
            prefix = ("[done] " if "x" in box.lower() else "[to do] ") if box else ""
            out.append("<li>" + html.escape(prefix) + _inline(listMatch.group(3)))
        elif lists and indent > 0:
            out.append(" " + _inline(stripped))
        elif stripped.startswith("<") and stripped.endswith(">"):
            # HTML inside a README is not trusted: keep only its text.
            text = re.sub(r"<[^>]*>", " ", stripped).strip()
            if text:
                paragraph.append(text)
        else:
            closeLists()
            paragraph.append(stripped)
        i += 1
    flush()
    closeLists()
    return "\n".join(out)
