"""Pages, profiles and answers other people wrote are searched with regular expressions.
One that retries from every character of a long run takes minutes on it (a 100 KB word
once froze the app for 73 s), so every pattern written in the code is timed on such runs."""
import ast
import re
import time

from conftest import REPO

RUNS = ["a", "a.", "a-", "1", "1.", "0x", " ", "\n", "<", "(", "<a ", "<script", "a@", "http://", "notion.so/", "gitlab.com/a/"]
SIZE = 20_000
LIMIT = 0.5          # linear patterns take milliseconds; quadratic ones seconds


def _patterns():
    for root in ("services", "utils", "routes"):
        for path in sorted((REPO / root).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and getattr(node.func.value, "id", "") == "re" and node.args
                        and node.func.attr in ("compile", "search", "findall", "finditer", "sub", "split", "match")):
                    continue
                pattern = node.args[0]
                if not (isinstance(pattern, ast.Constant) and isinstance(pattern.value, str)):
                    continue        # built from parts: tests of what reads them cover those
                flags = 0
                for arg in [*node.args[1:], *(k.value for k in node.keywords)]:
                    for part in ast.walk(arg):
                        if isinstance(part, ast.Attribute) and getattr(part.value, "id", "") == "re":
                            value = getattr(re, part.attr, None)
                            flags |= value if isinstance(value, int) else 0
                yield f"{path.relative_to(REPO)}:{node.lineno}", node.func.attr, pattern.value, flags


# Only ever matched against a whole short value (fullmatch), never searched in text
WHOLE_VALUES = ("services/investigations/search.py",)


def test_no_pattern_is_slow_on_a_long_run():
    slow = []
    for where, how, pattern, flags in _patterns():
        compiled = re.compile(pattern, flags)
        for run in RUNS:
            text = (run * (SIZE // len(run) + 1))[:SIZE] + "!"
            started = time.perf_counter()
            if how == "match" or where.startswith(WHOLE_VALUES):
                compiled.match(text)
            else:
                for _ in compiled.finditer(text):
                    pass
            if time.perf_counter() - started > LIMIT:
                slow.append(f"{where} on {run!r}: {pattern[:70]}")
                break
    assert not slow, "\n".join(slow)
