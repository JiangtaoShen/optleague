"""An agent's own Python modules in its kb/, used by its entries.

An entry may import modules that its side keeps in kb/ (kb/tools/ls.py is `tools.ls`). When the entry is accepted, the
modules it imports are copied into it, so later changes to kb/ never change an entry already in the library. For the
worker the entry and its modules travel as one packed string.
"""
import ast
import json
import pathlib
import re
import sys

from .worker.host import PACKED

MAX_MODULES = 40
MAX_MODULE_CHARS = 200_000            # all modules of one entry together
PATH = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(/[A-Za-z_][A-Za-z0-9_]*){0,3}\.py")


def pack(code, modules):
    """The executable form of code that uses modules {path: text}; plain code if there are none."""
    return PACKED + json.dumps({"entry": code, "modules": dict(sorted(modules.items()))}) if modules else code


def imported(code):
    """(module, names) for each import in code; names only for `from module import names`."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []                                    # the code checks report it
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(a.name, ()) for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.append((node.module, tuple(a.name for a in node.names)))
    return found


def resolve(code, kb, allowed):
    """The modules of kb that code needs, directly or through each other: ({path: text}, errors). Imports of allowed
    packages are left alone; any other import must be found in kb."""
    kb, modules, errors, todo = pathlib.Path(kb), {}, [], [code]
    while todo:
        for module, names in imported(todo.pop()):
            if module.split(".")[0] in allowed:
                continue
            if module.split(".")[0] in sys.stdlib_module_names:
                errors.append(f"import of {module} is not allowed")
                continue
            base = kb / pathlib.Path(*module.split("."))
            candidates = [base.with_suffix(".py"), base / "__init__.py"] + [base / f"{n}.py" for n in names]
            found = [p for p in candidates if p.is_file()]
            if not found and not base.is_dir():
                errors.append(f"import of {module}: there is no kb/{module.replace('.', '/')}.py, and it is not an allowed package")
            for p in found + [q for part in range(1, len(module.split("."))) for q in [kb / pathlib.Path(*module.split(".")[:part]) / "__init__.py"] if q.is_file()]:
                rel = p.relative_to(kb).as_posix()
                if rel in modules:
                    continue
                if not PATH.fullmatch(rel):
                    errors.append(f"kb/{rel[:60]}: a module path must be at most 4 levels of letters, digits and '_'")
                    continue
                modules[rel] = p.read_text(encoding="utf-8", errors="replace")
                todo.append(modules[rel])
    if len(modules) > MAX_MODULES or sum(map(len, modules.values())) > MAX_MODULE_CHARS:
        errors.append(f"an entry may use at most {MAX_MODULES} modules of kb/ with {MAX_MODULE_CHARS} characters together")
    return modules, sorted(set(errors))


def names(modules):
    """The top-level names under which the modules can be imported."""
    return {p.split("/")[0].removesuffix(".py") for p in modules}
