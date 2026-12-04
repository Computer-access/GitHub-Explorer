"""Translations of GitHub Explorer.

    python tools/translations.py            make locale/<lang>/LC_MESSAGES/ghexplorer.mo from the .po files
    python tools/translations.py --check    list strings that a translation does not have yet
    python tools/translations.py --merge OLD.po   copy matching translations from another .po into kn (fills gaps)
"""
import ast
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = sorted((ROOT / "ghx").glob("*.py")) + [ROOT / "app.py"]


def sourceStrings():
    strings = set()
    for path in SOURCES:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "_" and node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    strings.add(arg.value)
    return strings


def readPo(path):
    entries = {}
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    for block in re.split(r"\n[ \t]*\n", text):
        msgid = msgstr = target = None
        fuzzy = False
        for raw in block.splitlines():
            line = raw.strip()
            if line.startswith("#,") and "fuzzy" in line:
                fuzzy = True
            elif line.startswith("msgid "):
                msgid, target = ast.literal_eval(line[6:]), "id"
            elif line.startswith("msgstr "):
                msgstr, target = ast.literal_eval(line[7:]), "str"
            elif line.startswith('"'):
                if target == "id":
                    msgid += ast.literal_eval(line)
                elif target == "str":
                    msgstr += ast.literal_eval(line)
        if msgid is not None and msgstr is not None and not fuzzy and (msgstr or msgid == ""):
            entries[msgid] = msgstr
    return entries


def quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def writePo(path, entries, lang):
    lines = [f"# {lang} translation of GitHub Explorer.",
             "# Access keys keep the English letter in brackets, for example (&A), so they work on an English keyboard.",
             'msgid ""', 'msgstr ""', '"Project-Id-Version: ghexplorer\\n"', f'"Language: {lang}\\n"',
             '"MIME-Version: 1.0\\n"', '"Content-Type: text/plain; charset=UTF-8\\n"',
             '"Content-Transfer-Encoding: 8bit\\n"', ""]
    for msgid in sorted(k for k in entries if k):
        lines += [f"msgid {quote(msgid)}", f"msgstr {quote(entries[msgid])}", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def writeMo(entries, path):
    keys = sorted(entries)
    ids = strs = b""
    offsets = []
    for key in keys:
        k, v = key.encode("utf-8"), entries[key].encode("utf-8")
        offsets.append((len(ids), len(k), len(strs), len(v)))
        ids += k + b"\0"
        strs += v + b"\0"
    keyStart = 7 * 4 + 16 * len(keys)
    valueStart = keyStart + len(ids)
    koffsets, voffsets = [], []
    for o1, l1, o2, l2 in offsets:
        koffsets += [l1, o1 + keyStart]
        voffsets += [l2, o2 + valueStart]
    output = struct.pack("Iiiiiii", 0x950412DE, 0, len(keys), 7 * 4, 7 * 4 + len(keys) * 8, 0, 0)
    output += struct.pack(f"{len(koffsets)}i", *koffsets) + struct.pack(f"{len(voffsets)}i", *voffsets)
    path.write_bytes(output + ids + strs)


def main(args):
    pos = sorted(ROOT.glob("locale/*/LC_MESSAGES/ghexplorer.po"))
    if "--merge" in args:
        other = readPo(Path(args[args.index("--merge") + 1]))
        target = ROOT / "locale" / "kn" / "LC_MESSAGES" / "ghexplorer.po"
        mine = readPo(target) if target.exists() else {"": ""}
        wanted = sourceStrings()
        added = 0
        for msgid in wanted:
            if msgid not in mine and msgid in other:
                mine[msgid] = other[msgid]
                added += 1
        writePo(target, mine, "kn")
        print(f"merged {added} translations into {target.relative_to(ROOT)}")
        return
    if "--check" in args:
        strings = sourceStrings()
        for po in pos:
            have = readPo(po)
            missing = sorted(strings - set(have))
            print(f"{po.relative_to(ROOT)}: {len(strings) - len(missing)} of {len(strings)} translated")
            for text in missing:
                print(f"  MISSING: {text!r}")
        return
    for po in pos:
        entries = readPo(po)
        writeMo(entries, po.with_suffix(".mo"))
        print(f"{po.with_suffix('.mo').relative_to(ROOT)} ({len(entries) - 1} strings)")


if __name__ == "__main__":
    main(sys.argv[1:])
