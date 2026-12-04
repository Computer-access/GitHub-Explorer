# GitHub Explorer, a portable GitHub program for screen reader users.
# License: GNU General Public License v3 (GPL-3.0)

"""A small YAML reader, enough for GitHub issue forms, template front matter and config.yml.

Supports mappings, sequences (also "key:" followed by "- item" at the same indent),
block scalars (| and >), quoted strings, inline lists and true/false/null.
It never runs code. No NVDA or wx imports.
"""

import json

_BLOCK = ("|", "|-", "|+", ">", ">-", ">+")


def load(text):
    lines = (text or "").replace("\r\n", "\n").replace("\t", "  ").split("\n")
    parser = _Parser(lines)
    try:
        return parser.node(0)
    except (ValueError, IndexError):
        return None


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def _significant(line):
    stripped = line.strip()
    return bool(stripped) and not stripped.startswith("#") and stripped not in ("---", "...")


def _splitOutsideQuotes(text, sep):
    quote = None
    for i, ch in enumerate(text):
        if quote:
            if ch == quote:
                quote = None
        elif ch in "\"'":
            quote = ch
        elif text.startswith(sep, i):
            return i
    return -1


def _keyValue(text):
    """Return (key, rest) when text is "key: value" or "key:", else None."""
    if text.endswith(":") and _splitOutsideQuotes(text[:-1], ": ") < 0 and not text.startswith(("\"", "'", "[", "{")):
        return _scalar(text[:-1]), ""
    pos = _splitOutsideQuotes(text, ": ")
    if pos <= 0:
        if text.endswith(":") and text[0] in "\"'":
            return _scalar(text[:-1]), ""
        return None
    return _scalar(text[:pos]), text[pos + 2:].strip()


def _scalar(text):
    text = text.strip()
    comment = _splitOutsideQuotes(text, " #")
    if comment >= 0:
        text = text[:comment].rstrip()
    if not text:
        return None
    if text.startswith('"') and text.endswith('"') and len(text) >= 2:
        try:
            return json.loads(text)
        except ValueError:
            return text[1:-1]
    if text.startswith("'") and text.endswith("'") and len(text) >= 2:
        return text[1:-1].replace("''", "'")
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        items, start, quote = [], 0, None
        for i, ch in enumerate(inner):
            if quote:
                if ch == quote:
                    quote = None
            elif ch in "\"'":
                quote = ch
            elif ch == ",":
                items.append(inner[start:i])
                start = i + 1
        items.append(inner[start:])
        return [_scalar(item) for item in items if item.strip()]
    lower = text.lower()
    if lower in ("true", "yes", "on"):
        return True
    if lower in ("false", "no", "off"):
        return False
    if lower in ("null", "~"):
        return None
    return text


class _Parser:
    def __init__(self, lines):
        self.lines = lines
        self.i = 0

    def _peek(self):
        while self.i < len(self.lines) and not _significant(self.lines[self.i]):
            self.i += 1
        if self.i >= len(self.lines):
            return None
        return self.lines[self.i]

    def node(self, minIndent):
        line = self._peek()
        if line is None or _indent(line) < minIndent:
            return None
        indent = _indent(line)
        if line.strip().startswith("- ") or line.strip() == "-":
            return self.sequence(indent)
        return self.mapping(indent)

    def block(self, parentIndent, style):
        collected = []
        while self.i < len(self.lines):
            line = self.lines[self.i]
            if line.strip() and _indent(line) <= parentIndent:
                break
            collected.append(line)
            self.i += 1
        while collected and not collected[-1].strip():
            collected.pop()
        widths = [_indent(l) for l in collected if l.strip()]
        cut = min(widths) if widths else 0
        rows = [l[cut:] if l.strip() else "" for l in collected]
        if style.startswith(">"):
            text, paragraph = [], []
            for row in rows:
                if row and not row.startswith(" "):
                    paragraph.append(row)
                else:
                    if paragraph:
                        text.append(" ".join(paragraph))
                        paragraph = []
                    text.append(row)
            if paragraph:
                text.append(" ".join(paragraph))
            value = "\n".join(text)
        else:
            value = "\n".join(rows)
        return value if style.endswith("-") else value + "\n"

    def value(self, rest, indent):
        if rest in _BLOCK:
            return self.block(indent, rest)
        if rest.startswith("[") and not rest.rstrip().endswith("]"):
            # a flow list over several lines
            parts = [rest]
            while self.i < len(self.lines):
                line = self.lines[self.i]
                self.i += 1
                parts.append(line.strip())
                if line.strip().endswith("]"):
                    break
            return _scalar(" ".join(parts))
        if rest:
            return _scalar(rest)
        line = self._peek()
        if line is None:
            return None
        if _indent(line) > indent:
            return self.node(_indent(line))
        if _indent(line) == indent and (line.strip().startswith("- ") or line.strip() == "-"):
            return self.sequence(indent)
        return None

    def mapping(self, indent):
        result = {}
        while True:
            line = self._peek()
            if line is None or _indent(line) != indent or line.strip().startswith("- "):
                return result
            pair = _keyValue(line.strip())
            self.i += 1
            if pair is None:
                continue
            key, rest = pair
            result[key] = self.value(rest, indent)

    def sequence(self, indent):
        items = []
        while True:
            line = self._peek()
            if line is None or _indent(line) != indent or not (line.strip().startswith("- ") or line.strip() == "-"):
                return items
            content = line.strip()[1:].strip()
            if not content:
                self.i += 1
                items.append(self.node(indent + 1))
            elif _keyValue(content) is not None and not content.startswith(("\"", "'", "[")):
                # "- key: value" starts a mapping whose keys line up with "key"
                childIndent = indent + (len(line.strip()) - len(content))
                self.lines[self.i] = " " * childIndent + content
                items.append(self.mapping(childIndent))
            else:
                self.i += 1
                items.append(_scalar(content))
