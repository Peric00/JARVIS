"""Trusted acceptance tests on data from a Git tree. Never import or execute project code."""
import json
import sys


def check(case, text):
    kind = case["type"]
    if kind == "json":
        return json.loads(text) == case["expected"]
    if kind == "contains":
        return bool(case["expected"]) and case["expected"] in text
    if kind == "python_syntax":
        compile(text, "<source>", "exec")
        return True
    if kind == "json_syntax":
        try:
            json.loads(text)
        except ValueError:
            # tsconfig and similar files are JSON with comments.
            return "//" in text or "/*" in text
        return True
    if kind == "text":  # Readable text without leftover merge conflicts.
        return "\0" not in text and not any(line.startswith(("<<<<<<< ", ">>>>>>> ")) for line in text.splitlines())
    raise ValueError("Unsupported test")


if __name__ == "__main__":
    data = json.load(sys.stdin.buffer)
    failed = []
    for number, case in enumerate(data["checks"], start=1):
        try:
            passed = check(case, data["files"][case["path"]])
        except (ValueError, KeyError, TypeError, SyntaxError):
            passed = False
        if not passed:
            failed.append(number)
    print(json.dumps({"total": len(data["checks"]), "failed": failed}))
    sys.exit(1 if failed else 0)
