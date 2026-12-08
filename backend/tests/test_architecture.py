"""Layer rules: which module may import which (docs/design/architecture.md).

Every module in backend/app is read with `ast` (nothing is imported or run)
and its imports are checked against the layer it belongs to. A module's
layer is its folder (app/core/schema.py is in core); modules not moved into
a layer folder yet are listed in LAYER_OF. See the architecture document.
"""

import ast
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"

# One folder per layer: app/core, app/solver, app/store, app/api, app/llm.
LAYER_FOLDERS = {"core", "solver", "store", "api", "llm"}

# Modules still directly in app/, not yet moved into their layer's folder.
LAYER_OF = {
    "goals": "solver",
    "buffers": "solver",
    "priority": "solver",
    "pauses": "solver",
    "shortfall": "solver",
    "changes": "solver",
    "boundary": "solver",
    "solver": "solver",
    "storage": "store",
    "planner": "store",
    "api_models": "api",
    "main": "api",
}

# Layers each layer may import from (inside `app`).
ALLOWED = {
    "core": {"core"},
    "solver": {"core", "solver"},
    "store": {"core", "solver", "store"},
    "api": {"core", "store", "api"},
    "llm": {"core"},  # plus api_models, below
}

# The only api module the llm layer may import: the request and response
# shapes, which import nothing but core.
LLM_MAY_IMPORT = {"api_models"}

# Third-party packages only one layer may import.
PACKAGE_LAYER = {
    "ortools": "solver",
    "fastapi": "api",
    "starlette": "api",
    "uvicorn": "api",
    "dotenv": "api",
    "anthropic": "llm",
}

# Imports that break the rules today, as (importer, imported). Allowed until
# fixed, and must be removed from here once fixed. See "Current exceptions"
# in docs/design/architecture.md.
KNOWN_EXCEPTIONS: set[tuple[str, str]] = set()

# The exception list may only shrink. This ceiling holds every exception
# that existed when the layer rules were introduced; KNOWN_EXCEPTIONS must
# stay inside it, so a new exception cannot be added by listing it above.
# When an exception is fixed, remove it here too (the ceiling only goes
# down). Never add to this set.
EXCEPTION_CEILING: frozenset[tuple[str, str]] = frozenset()


def module_names() -> list[str]:
    """Every module in app, by its name inside the package (for example
    "schema", or "llm.prompts" once folders exist)."""
    names = []
    for path in sorted(APP.rglob("*.py")):
        if path.name == "__init__.py":
            continue
        names.append(".".join(path.relative_to(APP).with_suffix("").parts))
    return names


def layer_of(module: str) -> str | None:
    """The layer of a module: its folder ("core.schema" is in core), or its
    entry in LAYER_OF for a module still directly in app/."""
    folder = module.split(".")[0]
    if module.startswith("llm_"):
        return "llm"
    if folder in LAYER_FOLDERS and ("." in module or module not in LAYER_OF):
        return folder
    return LAYER_OF.get(module)


def imports_of(module: str) -> tuple[set[str], set[str]]:
    """The app modules and the top-level third-party packages a module
    imports."""
    path = APP.joinpath(*module.split(".")).with_suffix(".py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    package = module.split(".")[:-1]  # for relative imports
    internal, external = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            # Relative imports ("from .x import y", "from . import x") start
            # from the importing module's package; level 1 is that package.
            base = ["app", *package[: len(package) - (node.level - 1)]] if node.level else []
            source = ".".join(base + ([node.module] if node.module else []))
            if source == "app" or node.module is None or is_package(source):
                # "from app import planner", "from app.store import planner":
                # the names are the modules.
                names = [f"{source}.{alias.name}" for alias in node.names]
            else:
                names = [source]
        else:
            continue
        for name in names:
            if name == "app" or name.startswith("app."):
                internal.add(name.removeprefix("app.").removeprefix("app"))
            else:
                external.add(name.split(".")[0])
    internal.discard("")
    return internal, external


def is_package(dotted: str) -> bool:
    """Whether "app.x.y" is a folder (a package) rather than a module."""
    parts = dotted.split(".")[1:]
    return bool(parts) and APP.joinpath(*parts).is_dir()


def broken_rules(module: str) -> list[str]:
    layer = layer_of(module)
    internal, external = imports_of(module)
    problems = []
    for target in sorted(internal):
        target_layer = layer_of(target)
        allowed = target_layer in ALLOWED[layer] or (layer == "llm" and target in LLM_MAY_IMPORT)
        if not allowed and (module, target) not in KNOWN_EXCEPTIONS:
            problems.append(f"{module} ({layer}) imports {target} ({target_layer})")
    for package in sorted(external):
        owner = PACKAGE_LAYER.get(package)
        if owner is not None and owner != layer:
            problems.append(f"{module} ({layer}) imports {package}, which only the {owner} layer may use")
    return problems


# --- Tests -----------------------------------------------------------------------

def test_every_module_has_a_layer():
    missing = [m for m in module_names() if layer_of(m) is None]
    assert missing == [], f"give these a layer in test_architecture.py and architecture.md: {missing}"


@pytest.mark.parametrize("module", module_names())
def test_imports_follow_the_layer_rules(module):
    assert broken_rules(module) == []


def test_the_exception_list_only_shrinks():
    added = KNOWN_EXCEPTIONS - EXCEPTION_CEILING
    assert not added, f"new layer exceptions are not allowed; fix the import instead: {sorted(added)}"


def test_known_exceptions_still_exist():
    """A fixed exception must leave the list, so the list stays true."""
    for importer, imported in KNOWN_EXCEPTIONS:
        assert imported in imports_of(importer)[0], f"{importer} no longer imports {imported}: remove it"


# --- The checker catches what it should --------------------------------------------
# Fake modules in a temporary folder, so the rules are tested without
# adding bad code to app.

@pytest.fixture
def fake_app(tmp_path, monkeypatch):
    monkeypatch.setattr(__import__(__name__), "APP", tmp_path)
    return tmp_path


def write(folder: Path, name: str, source: str) -> None:
    path = folder.joinpath(*name.split(".")).with_suffix(".py")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")


@pytest.mark.parametrize("module, source, expected", [
    ("llm_chat", "from app.solver import solve_week\n", "llm_chat (llm) imports solver (solver)"),
    ("llm.prompts", "from app import planner\n", "llm.prompts (llm) imports planner (store)"),
    ("llm_chat", "import ortools\n", "only the solver layer"),
    ("core.schema", "from app.storage import Store\n", "core.schema (core) imports storage (store)"),
    ("main", "from app.goals import x\n", "main (api) imports goals (solver)"),
    ("goals", "from fastapi import FastAPI\n", "only the api layer"),
])
def test_a_forbidden_import_is_caught(fake_app, module, source, expected):
    write(fake_app, module, source)
    problems = broken_rules(module)
    assert any(expected in p for p in problems), problems


@pytest.mark.parametrize("module, source", [
    ("llm_chat", "from app.api_models import ChangeRequest\nfrom app.core.schema import Rule\nimport anthropic\n"),
    ("planner", "from app.solver import solve_week\nfrom app.storage import Store\n"),
    ("main", "from app.planner import plan_week\n"),
])
def test_an_allowed_import_passes(fake_app, module, source):
    write(fake_app, module, source)
    assert broken_rules(module) == []


def test_relative_imports_are_resolved(fake_app):
    write(fake_app, "llm.chat", "from . import prompts\nfrom ..solver import solve_week\n")
    internal, _ = imports_of("llm.chat")
    assert internal == {"llm.prompts", "solver"}
