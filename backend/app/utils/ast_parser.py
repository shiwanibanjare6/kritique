"""
AST (Abstract Syntax Tree) analysis for changed Python files.

A git diff only shows the changed lines, not the structure around them.
So for every changed .py file we fetch the FULL new version of the file
(at the PR's head commit) and parse it with Python's built-in `ast` module.

From the tree we get:
- which functions / classes the changed lines belong to
- how many functions and classes the file has
- long functions (more than MAX_FUNCTION_LINES lines)
- the deepest nesting of if / for / while / try / with blocks
- a syntax error, if the new code cannot even be parsed

Each AST node knows its start line (`lineno`) and end line (`end_lineno`),
so "is changed line X inside function F?" is just
`F.lineno <= X <= F.end_lineno`.
"""

import ast


MAX_FUNCTION_LINES = 50
MAX_NESTING_DEPTH = 4

# Blocks that add one level of nesting.
NESTING_NODES = (
    ast.If,
    ast.For,
    ast.AsyncFor,
    ast.While,
    ast.Try,
    ast.With,
    ast.AsyncWith,
    ast.Match,
)

# ast.TryStar only exists on Python 3.11+.
if hasattr(ast, "TryStar"):
    NESTING_NODES = NESTING_NODES + (ast.TryStar,)

FUNCTION_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)


def is_python_file(filename: str) -> bool:
    return filename.endswith(".py")


def _nesting_depth(node: ast.AST, depth: int = 0) -> int:
    """Deepest block nesting inside `node`. Nested functions/classes start counting again."""
    deepest = depth

    for child in ast.iter_child_nodes(node):
        if isinstance(child, FUNCTION_NODES + (ast.ClassDef,)):
            continue

        child_depth = depth + 1 if isinstance(child, NESTING_NODES) else depth
        deepest = max(deepest, _nesting_depth(child, child_depth))

    return deepest


def _collect_symbols(tree: ast.AST) -> list[dict]:
    """
    Walk the tree and return every function and class with its line range.

    Names are qualified with their parent, e.g. "UserService.login",
    so two methods with the same name in different classes are not mixed up.
    """
    symbols = []

    def visit(node: ast.AST, parent_name: str | None):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, FUNCTION_NODES + (ast.ClassDef,)):
                name = f"{parent_name}.{child.name}" if parent_name else child.name
                is_function = isinstance(child, FUNCTION_NODES)

                symbols.append(
                    {
                        "name": name,
                        "type": "function" if is_function else "class",
                        "start_line": child.lineno,
                        "end_line": child.end_lineno or child.lineno,
                        "lines": (child.end_lineno or child.lineno) - child.lineno + 1,
                        "nesting_depth": _nesting_depth(child) if is_function else 0,
                    }
                )

                visit(child, name)
            else:
                visit(child, parent_name)

    visit(tree, None)
    return symbols


def _innermost_symbol(symbols: list[dict], line: int) -> dict | None:
    """The smallest function/class whose line range contains `line`."""
    containing = [s for s in symbols if s["start_line"] <= line <= s["end_line"]]

    if not containing:
        return None

    return min(containing, key=lambda s: s["lines"])


def analyze_python_source(source: str, changed_lines: set[int] | None = None) -> dict:
    """
    Parse one Python file and describe its structure.

    `changed_lines` are line numbers in the NEW file that the PR added
    or modified (taken from the diff).
    """
    changed_lines = changed_lines or set()

    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return {
            "parsed": False,
            "syntax_error": {
                "line": exc.lineno,
                "message": exc.msg,
            },
            "function_count": 0,
            "class_count": 0,
            "changed_symbols": [],
            "long_functions": [],
            "deeply_nested_functions": [],
            "max_nesting_depth": 0,
        }

    symbols = _collect_symbols(tree)
    functions = [s for s in symbols if s["type"] == "function"]

    changed_symbols = []
    for line in sorted(changed_lines):
        symbol = _innermost_symbol(symbols, line)
        name = symbol["name"] if symbol else "<module level>"
        if name not in changed_symbols:
            changed_symbols.append(name)

    long_functions = [
        {"name": f["name"], "lines": f["lines"], "start_line": f["start_line"]}
        for f in functions
        if f["lines"] > MAX_FUNCTION_LINES
    ]

    deeply_nested = [
        {"name": f["name"], "depth": f["nesting_depth"], "start_line": f["start_line"]}
        for f in functions
        if f["nesting_depth"] > MAX_NESTING_DEPTH
    ]

    return {
        "parsed": True,
        "syntax_error": None,
        "function_count": len(functions),
        "class_count": len(symbols) - len(functions),
        "changed_symbols": changed_symbols,
        "long_functions": long_functions,
        "deeply_nested_functions": deeply_nested,
        "max_nesting_depth": max((f["nesting_depth"] for f in functions), default=0),
    }


def describe_structure(structure: dict | None) -> str:
    """Short human-readable text, used in the PR summary and the GitHub comment."""
    if not structure:
        return ""

    if not structure["parsed"]:
        error = structure["syntax_error"]
        return f"⚠️ Syntax error on line {error['line']}: {error['message']}"

    parts = [
        f"{structure['function_count']} function(s), {structure['class_count']} class(es)",
    ]

    if structure["changed_symbols"]:
        parts.append("Changed: " + ", ".join(f"`{s}`" for s in structure["changed_symbols"]))

    if structure["long_functions"]:
        parts.append(
            "Long functions: "
            + ", ".join(f"`{f['name']}` ({f['lines']} lines)" for f in structure["long_functions"])
        )

    if structure["deeply_nested_functions"]:
        parts.append(
            "Deep nesting: "
            + ", ".join(f"`{f['name']}` (depth {f['depth']})" for f in structure["deeply_nested_functions"])
        )

    return " | ".join(parts)
