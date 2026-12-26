#!/usr/bin/env python3
"""Scan a project and emit everything the installation plan needs as one JSON blob.

Usage:
    python3 detect_stack.py [PROJECT_PATH]

The point is to stop the skill from guessing. Which CLI tool is in use, which
languages are present, where the venv lives, which package manager, which
quality tools are already installed — all of that is measurable. Nothing
measurable should be assumed, because a hook installed on a wrong assumption
fails silently (miss the venv and you get 'ruff: command not found', after
which the hook skips quietly forever).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

SKIP = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__", "dist",
    "build", ".mypy_cache", ".ruff_cache", ".pytest_cache", ".next", ".nuxt",
    "target", "vendor", ".tox", "site-packages", ".idea", ".vscode",
}

# CLI tool → (detection markers, hook config path)
CLI_TOOLS = {
    "claude-code": {
        "markers": [".claude", "CLAUDE.md", ".claude/settings.json"],
        "hook_config": ".claude/settings.json",
        "hooks_key": "hooks",
        "project_dir_var": "CLAUDE_PROJECT_DIR",
        "write_matcher": "Edit|Write|MultiEdit|NotebookEdit",
    },
    "codex": {
        "markers": [".codex", "AGENTS.md", ".codex/hooks.json"],
        "hook_config": ".codex/hooks.json",
        "hooks_key": "hooks",
        "project_dir_var": None,
        "write_matcher": "apply_patch|Edit|Write|shell",
    },
    "factory-droid": {
        "markers": [".factory", ".factory/hooks.json", ".factory/settings.json"],
        "hook_config": ".factory/hooks.json",
        "hooks_key": "hooks",
        "project_dir_var": "FACTORY_PROJECT_DIR",
        "write_matcher": "Create|Edit|ApplyPatch",
    },
}

QUALITY_TOOLS = [
    "ruff", "pyright", "mypy", "ty", "pylint", "pytest", "bandit", "pip-audit",
    "vulture", "nbstripout", "pre-commit", "gitleaks", "hadolint", "shellcheck",
    "shfmt", "yamllint", "trivy", "semgrep", "eslint", "prettier", "tsc", "biome",
]


def sh(cmd: list[str], cwd: Path) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                           timeout=20, check=False)
        return p.returncode, (p.stdout or "").strip()
    except Exception:
        return 1, ""


def walk_files(root: Path, limit: int = 20000):
    count = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP and not d.startswith(".venv")]
        for fn in filenames:
            count += 1
            if count > limit:
                return
            yield Path(dirpath) / fn


def detect_git(root: Path) -> dict:
    code, top = sh(["git", "rev-parse", "--show-toplevel"], root)
    if code != 0:
        return {"is_repo": False}
    _, branch = sh(["git", "rev-parse", "--abbrev-ref", "HEAD"], root)
    ccode, _ = sh(["git", "rev-parse", "HEAD"], root)
    _, hookspath = sh(["git", "config", "core.hooksPath"], root)
    installed = []
    for h in ("pre-commit", "pre-push"):
        hp = Path(top) / ".git" / "hooks" / h
        if hp.exists():
            txt = hp.read_text(errors="ignore")[:2000]
            installed.append({"hook": h, "managed_by_pre_commit": "pre-commit" in txt})
    return {
        "is_repo": True,
        "toplevel": top,
        "branch": branch,
        "has_commits": ccode == 0,
        "core_hooks_path": hookspath or None,
        "installed_git_hooks": installed,
    }


def detect_cli_tools(root: Path) -> list[dict]:
    found = []
    for name, spec in CLI_TOOLS.items():
        hits = [m for m in spec["markers"] if (root / m).exists()]
        cfg_path = root / spec["hook_config"]
        existing_hooks = None
        if cfg_path.is_file():
            try:
                data = json.loads(cfg_path.read_text(encoding="utf-8"))
                existing_hooks = sorted((data.get(spec["hooks_key"]) or {}).keys())
            except Exception:
                existing_hooks = "PARSE_ERROR"
        found.append({
            "name": name,
            "detected": bool(hits),
            "markers_found": hits,
            "hook_config": spec["hook_config"],
            "hook_config_exists": cfg_path.is_file(),
            "existing_hook_events": existing_hooks,
            "project_dir_var": spec["project_dir_var"],
            "write_matcher": spec["write_matcher"],
        })
    return found


def detect_python(root: Path, exts: dict) -> dict | None:
    if not (exts.get(".py") or exts.get(".ipynb") or (root / "pyproject.toml").exists()):
        return None
    venv = None
    for cand in (".venv", "venv", "env", ".virtualenv"):
        marker = root / cand / ("Scripts" if os.name == "nt" else "bin") / "python"
        if marker.exists() or (root / cand / "pyvenv.cfg").exists():
            venv = cand
            break
    manager = None
    if (root / "uv.lock").exists():
        manager = "uv"
    elif (root / "poetry.lock").exists():
        manager = "poetry"
    elif (root / "Pipfile.lock").exists() or (root / "Pipfile").exists():
        manager = "pipenv"
    elif (root / "environment.yml").exists() or os.environ.get("CONDA_PREFIX"):
        manager = "conda"
    elif (root / "pyproject.toml").exists() or (root / "requirements.txt").exists():
        manager = "pip"

    pyproject_text = ""
    if (root / "pyproject.toml").is_file():
        pyproject_text = (root / "pyproject.toml").read_text(errors="ignore")

    src_dirs = [d.name for d in root.iterdir()
                if d.is_dir() and d.name in ("src", "app", "lib") and d.name not in SKIP]
    test_dirs = [d.name for d in root.iterdir()
                 if d.is_dir() and d.name in ("tests", "test")]

    frameworks = []
    for needle, label in (
        ("fastapi", "FastAPI"), ("django", "Django"), ("flask", "Flask"),
        ("sqlalchemy", "SQLAlchemy"), ("pydantic", "Pydantic"),
        ("torch", "PyTorch"), ("lightgbm", "LightGBM"), ("xgboost", "XGBoost"),
        ("catboost", "CatBoost"), ("pandas", "pandas"), ("streamlit", "Streamlit"),
    ):
        blob = pyproject_text.lower()
        for req in ("requirements.txt", "requirements-dev.txt"):
            if (root / req).is_file():
                blob += (root / req).read_text(errors="ignore").lower()
        if needle in blob:
            frameworks.append(label)

    return {
        "venv": venv,
        "package_manager": manager,
        "has_pyproject": (root / "pyproject.toml").exists(),
        "ruff_configured": "[tool.ruff" in pyproject_text or (root / "ruff.toml").exists()
                           or (root / ".ruff.toml").exists(),
        "pyright_configured": "[tool.pyright" in pyproject_text
                              or (root / "pyrightconfig.json").exists(),
        "mypy_configured": "[tool.mypy" in pyproject_text or (root / "mypy.ini").exists()
                           or (root / "setup.cfg").exists(),
        "pytest_configured": "[tool.pytest" in pyproject_text
                             or (root / "pytest.ini").exists(),
        "source_dirs": src_dirs,
        "test_dirs": test_dirs,
        "notebook_count": exts.get(".ipynb", 0),
        "file_count": exts.get(".py", 0),
        "frameworks": sorted(set(frameworks)),
    }


def detect_node(root: Path, exts: dict) -> dict | None:
    pkg = root / "package.json"
    if not pkg.exists() and not (exts.get(".ts") or exts.get(".js")):
        return None
    manager = None
    for lock, name in (("pnpm-lock.yaml", "pnpm"), ("yarn.lock", "yarn"),
                       ("bun.lockb", "bun"), ("package-lock.json", "npm")):
        if (root / lock).exists():
            manager = name
            break
    pkg_data = {}
    if pkg.is_file():
        try:
            pkg_data = json.loads(pkg.read_text(errors="ignore"))
        except Exception:
            pkg_data = {}
    deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("devDependencies", {})}
    eslint_cfg = next(
        (n for n in ("eslint.config.js", "eslint.config.mjs", ".eslintrc.json",
                     ".eslintrc.cjs", ".eslintrc.js", ".eslintrc.yml")
         if (root / n).exists()), None)
    prettier_cfg = next(
        (n for n in (".prettierrc", ".prettierrc.json", ".prettierrc.js",
                     "prettier.config.js", ".prettierrc.yaml")
         if (root / n).exists()), None)
    return {
        "package_manager": manager or ("npm" if pkg.exists() else None),
        "typescript": (root / "tsconfig.json").exists() or bool(exts.get(".ts"))
                      or bool(exts.get(".tsx")),
        "eslint_config": eslint_cfg,
        "prettier_config": prettier_cfg,
        "biome": (root / "biome.json").exists() or (root / "biome.jsonc").exists(),
        "test_runner": next((r for r in ("vitest", "jest") if r in deps), None),
        "ts_file_count": exts.get(".ts", 0) + exts.get(".tsx", 0),
        "js_file_count": exts.get(".js", 0) + exts.get(".jsx", 0),
    }


CODE_EXTS = {
    ".py", ".ipynb", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte",
    ".go", ".rs", ".rb", ".java", ".kt", ".cs", ".c", ".h", ".cpp", ".hpp",
    ".php", ".swift", ".scala", ".sh", ".bash", ".zsh", ".sql", ".r",
}
PROSE_EXTS = {".md", ".mdx", ".rst", ".txt", ".adoc"}


def assess(exts: dict[str, int]) -> dict:
    """Summarise what the repo is made of.

    The point is to make 'there is no code here' impossible to overlook: the
    single most common failure of this skill is installing a code toolchain in a
    repo that contains only documents.
    """
    code = sum(n for e, n in exts.items() if e in CODE_EXTS)
    prose = sum(n for e, n in exts.items() if e in PROSE_EXTS)
    if code == 0:
        verdict = "no_code"
        note = ("No source files found. Gate what the repo actually contains "
                "(prose/config). Before adding a code toolchain, check whether "
                "CLAUDE.md DECLARES a language the project will use: if it does, "
                "install the minimal core for that language now; if it does not, "
                "install nothing for code and say why.")
    elif prose > code * 3:
        verdict = "prose_dominant"
        note = ("Documents dominate; code is incidental. Install prose gates "
                "plus only the tools matching the languages actually present.")
    else:
        verdict = "code_dominant"
        note = "Normal code repo; pick tools per language actually present."
    return {
        "verdict": verdict,
        "code_file_count": code,
        "prose_file_count": prose,
        "note": note,
    }


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    root = Path(args[0]).expanduser().resolve() if args else Path.cwd()
    if not root.is_dir():
        print(json.dumps({"error": f"no such directory: {root}"}), file=sys.stderr)
        return 1

    exts: dict[str, int] = {}
    dockerfiles: list[str] = []
    # (assess() is defined below and summarises exts once counting is done)
    for f in walk_files(root):
        exts[f.suffix] = exts.get(f.suffix, 0) + 1
        if f.name == "Dockerfile" or f.name.startswith("Dockerfile."):
            dockerfiles.append(str(f.relative_to(root)))

    claude_md = None
    for cand in ("CLAUDE.md", "AGENTS.md", "claude.md", ".claude/CLAUDE.md"):
        p = root / cand
        if p.is_file():
            claude_md = {
                "path": cand,
                "bytes": p.stat().st_size,
                "first_lines": "\n".join(
                    p.read_text(errors="ignore").splitlines()[:40]
                ),
            }
            break

    python = detect_python(root, exts)
    installed = {}
    search_path = os.environ.get("PATH", "")
    if python and python.get("venv"):
        bindir = root / python["venv"] / ("Scripts" if os.name == "nt" else "bin")
        if bindir.is_dir():
            search_path = f"{bindir}{os.pathsep}{search_path}"
    node_bin = root / "node_modules" / ".bin"
    if node_bin.is_dir():
        search_path = f"{node_bin}{os.pathsep}{search_path}"
    for tool in QUALITY_TOOLS:
        installed[tool] = shutil.which(tool, path=search_path)

    result = {
        "root": str(root),
        "claude_md": claude_md,
        "git": detect_git(root),
        "cli_tools": detect_cli_tools(root),
        "languages": {
            "python": python,
            "node": detect_node(root, exts),
            "shell": {"count": exts.get(".sh", 0) + exts.get(".bash", 0)}
                     if (exts.get(".sh") or exts.get(".bash")) else None,
            "docker": {"dockerfiles": dockerfiles} if dockerfiles else None,
            "yaml": {"count": exts.get(".yaml", 0) + exts.get(".yml", 0)}
                    if (exts.get(".yaml") or exts.get(".yml")) else None,
            "markdown": {"count": exts.get(".md", 0)} if exts.get(".md") else None,
        },
        "assessment": assess(exts),
        "extension_counts": dict(sorted(
            ((k, v) for k, v in exts.items() if k),
            key=lambda kv: -kv[1])[:25]),
        "installed_tools": {k: v for k, v in installed.items() if v},
        "missing_tools": [k for k, v in installed.items() if not v],
        "existing_quality_config": {
            "pre_commit_config": (root / ".pre-commit-config.yaml").exists(),
            "quality_hooks_dir": (root / ".quality-hooks").exists(),
            "editorconfig": (root / ".editorconfig").exists(),
            "ci_workflows": [
                str(p.relative_to(root))
                for p in (root / ".github" / "workflows").glob("*.y*ml")
            ] if (root / ".github" / "workflows").is_dir() else [],
        },
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
