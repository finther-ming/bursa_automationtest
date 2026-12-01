import ast
import io
import json
import os
import re
import subprocess
import sys
import tokenize

MESSAGE = (
    "Do not use comments to explain temporary patches or to leave notes for the next agent. "
    "Express intent through naming, types, or tests, and fix the root cause directly."
)
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
PY_EXT = {".py", ".pyi"}
JS_EXT = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}
SKIP_DIRS = {"node_modules", "vendor", "dist", "build", ".venv", "venv", "__pycache__"}
ENCODING_DECL = re.compile(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+")
HUNK = re.compile(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@")
TS_HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dune_comments_ts.js")


def git(root, *args):
    return subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def is_source(path):
    ext = os.path.splitext(path)[1].lower()
    return ext in PY_EXT | JS_EXT and ".min." not in path and not SKIP_DIRS.intersection(path.split("/"))


def added_lines(root):
    base = "HEAD" if git(root, "rev-parse", "--verify", "-q", "HEAD").returncode == 0 else EMPTY_TREE
    diff = git(root, "diff", "--no-color", "--no-ext-diff", "--unified=0",
               "--src-prefix=a/", "--dst-prefix=b/", base, "--").stdout
    lines, path = {}, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif path and (m := HUNK.match(line)):
            start, count = int(m.group(1)), int(m.group(2) or 1)
            lines.setdefault(path, set()).update(range(start, start + count))
    for path in git(root, "ls-files", "--others", "--exclude-standard", "-z").stdout.split("\0"):
        if path:
            lines[path] = None
    return {p: l for p, l in lines.items() if is_source(p)}


def python_spans(text):
    spans = []
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type != tokenize.COMMENT:
            continue
        row = tok.start[0]
        if row == 1 and tok.string.startswith("#!"):
            continue
        if row <= 2 and ENCODING_DECL.match(tok.line):
            continue
        spans.append((row, row))
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Expr) and (
            isinstance(node.value, ast.JoinedStr)
            or isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)
        ):
            spans.append((node.lineno, node.end_lineno))
    return spans


def js_spans(root, paths):
    if not paths:
        return {}
    try:
        run = subprocess.run(["node", TS_HELPER, root], input=json.dumps(paths), capture_output=True,
                             text=True, encoding="utf-8", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return json.loads(run.stdout) if run.returncode == 0 and run.stdout else {}


def touched(lines, start, end):
    return lines is None or any(n in lines for n in range(start, end + 1))


def find_hits(root):
    changed = added_lines(root)
    spans = {}
    for path in changed:
        if os.path.splitext(path)[1].lower() in PY_EXT:
            try:
                with tokenize.open(os.path.join(root, path)) as f:
                    spans[path] = python_spans(f.read())
            except (OSError, SyntaxError, ValueError, tokenize.TokenError):
                continue
    spans.update(js_spans(root, [p for p in changed if os.path.splitext(p)[1].lower() in JS_EXT]))
    return sorted((p, s) for p, ss in spans.items() for s, e in ss if touched(changed[p], s, e))


def hook_cwd():
    try:
        return json.load(sys.stdin).get("cwd") or os.getcwd()
    except ValueError:
        return os.getcwd()


def main():
    commit_mode = "--commit" in sys.argv
    cwd = os.getcwd() if commit_mode else hook_cwd()
    top = git(cwd, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return 0
    hits = find_hits(top.stdout.strip())
    if not hits:
        return 0
    where = "\n".join(f"{p}:{line}" for p, line in hits[:30])
    if len(hits) > 30:
        where += f"\n... and {len(hits) - 30} more"
    if commit_mode:
        print(f"{MESSAGE}\n{where}", file=sys.stderr)
        return 1
    print(json.dumps({"decision": "block", "reason": f"{MESSAGE}\n{where}"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
