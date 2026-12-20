from app.utils.ast_parser import analyze_python_source, describe_structure


SOURCE = '''
import os


class UserService:

    def login(self, user, password):
        if user:
            return True
        return False

    def logout(self, user):
        return None


def helper():
    for a in range(3):
        if a:
            while a:
                try:
                    with open("x") as f:
                        if f:
                            pass
                except Exception:
                    pass
                a -= 1
'''


def test_finds_functions_classes_and_changed_symbols():
    # line 9 is inside UserService.login
    result = analyze_python_source(SOURCE, changed_lines={9})

    assert result["parsed"] is True
    assert result["function_count"] == 3
    assert result["class_count"] == 1
    assert result["changed_symbols"] == ["UserService.login"]


def test_module_level_change():
    result = analyze_python_source(SOURCE, changed_lines={2})
    assert result["changed_symbols"] == ["<module level>"]


def test_deep_nesting_is_reported():
    result = analyze_python_source(SOURCE)

    assert result["max_nesting_depth"] == 6
    assert result["deeply_nested_functions"][0]["name"] == "helper"


def test_long_function_is_reported():
    body = "\n".join(f"    x{i} = {i}" for i in range(60))
    result = analyze_python_source(f"def big():\n{body}\n")

    assert result["long_functions"][0]["name"] == "big"
    assert result["long_functions"][0]["lines"] == 61


def test_syntax_error_is_caught():
    result = analyze_python_source("def broken(:\n    pass\n")

    assert result["parsed"] is False
    assert result["syntax_error"]["line"] == 1
    assert "Syntax error" in describe_structure(result)
