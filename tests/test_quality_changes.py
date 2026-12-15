from ops.quality_changes import calculate, changed_lines, passes


def test_hunks_and_deletions():
    assert changed_lines("@@ -1,0 +2,3 @@\na\n@@ -9 +11 @@\n@@ -11 +12,0 @@") == {
        2,
        3,
        4,
        11,
    }
    assert not changed_lines("")


def test_branch_sources_and_ignored_unchanged_lines():
    data = {
        "executed_lines": [1, 2],
        "missing_lines": [3, 4],
        "executed_branches": [[2, 4]],
        "missing_branches": [[2, -1], [5, 1]],
    }
    assert calculate(data, {2, 3}) == (1, 2, 1, 2)
    assert calculate(data, set()) == (0, 0, 0, 0)


def test_thresholds():
    assert passes((0, 0, 0, 0))
    assert passes((90, 100, 85, 100))
    assert not passes((89, 100, 100, 100))
    assert not passes((100, 100, 84, 100))
    assert passes((95, 100, 90, 100), critical=True)
    assert not passes((94, 100, 90, 100), critical=True)
    assert not passes((95, 100, 89, 100), critical=True)


def test_check_files(monkeypatch):
    from ops import quality_changes as quality

    with monkeypatch.context() as patch:
        patch.setattr(quality.subprocess, "check_output", lambda *a, **kw: "a.py")
        assert quality.git_diff("HEAD", "--name-only") == "a.py"

    def diff(base, *args):
        if "--name-only" in args:
            return "tests/test_a.py\napp.py\nother.py"
        return "" if args[-1] == "other.py" else "@@ -0,0 +1 @@"

    monkeypatch.setattr(quality, "git_diff", diff)
    assert not quality.check("base", {"files": {}})
    data = {
        "executed_lines": [1],
        "missing_lines": [],
        "executed_branches": [],
        "missing_branches": [],
    }
    assert quality.check("base", {"files": {"app.py": data}})
