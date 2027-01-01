from app.services.repository_compass import build_repository_compass


def _analyzed_file(path: str, language: str = "Python") -> dict:
    return {
        "filename": path,
        "language": language,
        "size_bytes": 42,
        "analysis": {
            "explanation": {
                "summary": f"Summary from {path}",
                "cyclomatic_complexity": 3,
            },
            "debugging": {"issues": [{"type": "sample"}]},
            "suggestions": {"overall_score": 81},
        },
    }


def test_compass_maps_only_resolvable_local_python_and_javascript_imports():
    files = [
        _analyzed_file("src/main.py"),
        _analyzed_file("src/helper.py"),
        _analyzed_file("web/index.js", "JavaScript"),
        _analyzed_file("web/utils.ts", "TypeScript"),
        _analyzed_file("java/Worker.java", "Java"),
        _analyzed_file("pkg/Helper.java", "Java"),
        _analyzed_file("cpp/worker.cpp", "C++"),
        _analyzed_file("cpp/worker.hpp", "C++"),
    ]
    sources = {
        "src/main.py": "import requests\nfrom .helper import run\n",
        "src/helper.py": "def run():\n    return True\n",
        "web/index.js": "import './utils';\n",
        "web/utils.ts": "export const ready = true;\n",
        "java/Worker.java": "import pkg.Helper;\nclass Worker {}\n",
        "pkg/Helper.java": "class Helper {}\n",
        "cpp/worker.cpp": '#include "worker.hpp"\nint work() { return 1; }\n',
        "cpp/worker.hpp": "int work();\n",
    }

    compass = build_repository_compass(files, sources)

    assert compass["entry_points"] == ["src/main.py", "web/index.js"]
    assert compass["relationships"] == [
        {
            "source": "cpp/worker.cpp",
            "target": "cpp/worker.hpp",
            "line": 1,
            "kind": "include",
        },
        {
            "source": "java/Worker.java",
            "target": "pkg/Helper.java",
            "line": 1,
            "kind": "import",
        },
        {
            "source": "src/main.py",
            "target": "src/helper.py",
            "line": 2,
            "kind": "import",
        },
        {
            "source": "web/index.js",
            "target": "web/utils.ts",
            "line": 1,
            "kind": "import",
        },
    ]
    main = next(item for item in compass["files"] if item["path"] == "src/main.py")
    assert main["summary"] == "Summary from src/main.py"
    assert main["complexity"] == 3
    assert main["issue_count"] == 1
    assert "filename-based candidates" in compass["scope_note"]
