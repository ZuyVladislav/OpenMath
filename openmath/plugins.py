"""User plugin registry for custom OpenMath engineering functions.

Supports three extension mechanisms with zero external or GPL dependencies:
1. Runtime registration: ``register_plugin_function(name, fn, ...)`` or ``@plugin_function(...)``
2. Directory auto-loading: ``load_plugins_from_dir(path)``
3. Python packaging entry points: ``load_entry_point_plugins(group="openmath.plugins")``

All registered functions are automatically exposed inside OpenMath calculation sheets via
``get_plugin_builtins()`` (wired into ``openmath.engine.gost_catalog.make_gost_builtins``).
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
import pathlib
import re
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

_IDENT_RE = re.compile(r"^[A-Za-zА-Яа-яЁё_][A-Za-zА-Яа-яЁё0-9_]*$")
_LOCK = threading.RLock()


@dataclass(frozen=True, slots=True)
class PluginEntry:
    """Metadata and callable for a registered OpenMath plugin function."""

    name: str
    fn: Callable[..., Any]
    description: str = ""
    category: str = "Custom"
    source: str = "manual"
    module: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "category": self.category,
            "source": self.source,
            "module": self.module,
        }


_REGISTRY: dict[str, PluginEntry] = {}


def register_plugin_function(
    name: str,
    fn: Callable[..., Any],
    *,
    description: str = "",
    category: str = "Custom",
    source: str = "manual",
    overwrite: bool = True,
) -> dict[str, Any]:
    """Register a custom Python callable as an OpenMath worksheet function."""
    clean_name = str(name).strip()
    if not clean_name or not _IDENT_RE.match(clean_name):
        raise ValueError(f"Invalid OpenMath plugin function name: '{name}'")
    if not callable(fn):
        raise TypeError(f"Plugin '{clean_name}' must be callable, got {type(fn).__name__}")

    doc = (description or (getattr(fn, "__doc__", "") or "").strip().splitlines()[0] if (description or getattr(fn, "__doc__", "")) else "").strip()
    mod = str(getattr(fn, "__module__", "") or "")

    with _LOCK:
        if not overwrite and clean_name in _REGISTRY:
            raise ValueError(f"Plugin function '{clean_name}' is already registered.")
        entry = PluginEntry(
            name=clean_name,
            fn=fn,
            description=doc,
            category=(category or "Custom").strip() or "Custom",
            source=(source or "manual").strip() or "manual",
            module=mod,
        )
        _REGISTRY[clean_name] = entry
        return entry.to_dict()


def plugin_function(
    name: str | None = None,
    *,
    description: str = "",
    category: str = "Custom",
    auto_register: bool = False,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator marking a Python function for OpenMath plugin discovery (and optional immediate registration)."""

    def _decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        fn_name = (name or getattr(fn, "__name__", "")).strip()
        meta = {
            "name": fn_name,
            "description": description,
            "category": category,
        }
        setattr(fn, "_openmath_plugin_meta", meta)
        if auto_register:
            register_plugin_function(
                fn_name,
                fn,
                description=description,
                category=category,
                source="decorator",
            )
        return fn

    return _decorator


def unregister_plugin_function(name: str) -> bool:
    """Remove a previously registered plugin function by name."""
    with _LOCK:
        return _REGISTRY.pop(str(name).strip(), None) is not None


def clear_plugins() -> None:
    """Clear all registered plugin functions (useful in isolated tests)."""
    with _LOCK:
        _REGISTRY.clear()


def get_plugin_builtins() -> dict[str, Callable[..., Any]]:
    """Return a snapshot `{name: callable}` of all active plugin functions for the evaluator."""
    with _LOCK:
        return {k: entry.fn for k, entry in _REGISTRY.items()}


def list_plugins() -> list[dict[str, Any]]:
    """Return sorted metadata dictionaries for all registered plugin functions."""
    with _LOCK:
        entries = sorted(_REGISTRY.values(), key=lambda e: (e.category.lower(), e.name.lower()))
        return [e.to_dict() for e in entries]


def _register_from_module(mod: Any, source_label: str) -> list[dict[str, Any]]:
    loaded: list[dict[str, Any]] = []

    # 1. Explicit OPENMATH_PLUGINS dict mapping name -> callable or (callable, description[, category])
    explicit = getattr(mod, "OPENMATH_PLUGINS", None)
    if isinstance(explicit, dict):
        for fn_name, spec in explicit.items():
            if callable(spec):
                loaded.append(register_plugin_function(fn_name, spec, source=source_label))
            elif isinstance(spec, (tuple, list)) and len(spec) >= 2 and callable(spec[0]):
                desc = str(spec[1]) if len(spec) >= 2 else ""
                cat = str(spec[2]) if len(spec) >= 3 else "Custom"
                loaded.append(
                    register_plugin_function(fn_name, spec[0], description=desc, category=cat, source=source_label)
                )

    # 2. Explicit register(register_fn) hook
    reg_hook = getattr(mod, "register", None)
    if callable(reg_hook):
        def _bound_register(name: str, fn: Callable[..., Any], description: str = "", category: str = "Custom") -> dict[str, Any]:
            info = register_plugin_function(
                name,
                fn,
                description=description,
                category=category,
                source=source_label,
            )
            loaded.append(info)
            return info

        reg_hook(_bound_register)

    # 3. Functions decorated with @plugin_function
    for attr_name in dir(mod):
        obj = getattr(mod, attr_name, None)
        meta = getattr(obj, "_openmath_plugin_meta", None)
        if callable(obj) and isinstance(meta, dict):
            fn_name = str(meta.get("name") or attr_name)
            if not any(item["name"] == fn_name for item in loaded):
                loaded.append(
                    register_plugin_function(
                        fn_name,
                        obj,
                        description=str(meta.get("description") or ""),
                        category=str(meta.get("category") or "Custom"),
                        source=source_label,
                    )
                )

    return loaded


def load_plugins_from_dir(
    path: str | pathlib.Path,
    *,
    pattern: str = "*.py",
    recursive: bool = False,
) -> list[dict[str, Any]]:
    """Discover and load OpenMath plugin modules from a filesystem directory."""
    root = pathlib.Path(path).resolve()
    if not root.exists():
        raise FileNotFoundError(f"Plugin directory not found: {root}")
    if not root.is_dir():
        raise NotADirectoryError(f"Plugin path is not a directory: {root}")

    files = sorted(root.rglob(pattern) if recursive else root.glob(pattern))
    loaded: list[dict[str, Any]] = []
    for py_file in files:
        if not py_file.is_file() or py_file.name.startswith("_"):
            continue
        mod_name = f"openmath_user_plugin_{py_file.stem}_{abs(hash(str(py_file))) % 100000}"
        spec = importlib.util.spec_from_file_location(mod_name, py_file)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
        loaded.extend(_register_from_module(module, source_label=f"dir:{py_file.name}"))

    return loaded


def load_entry_point_plugins(group: str = "openmath.plugins") -> list[dict[str, Any]]:
    """Discover and load plugins exposed via Python package entry points (`group='openmath.plugins'`)."""
    raw_eps = importlib.metadata.entry_points()
    if hasattr(raw_eps, "select"):
        eps = list(raw_eps.select(group=group))
    elif isinstance(raw_eps, dict):
        eps = list(raw_eps.get(group, ()))
    else:
        eps = [ep for ep in raw_eps if getattr(ep, "group", None) == group]

    loaded: list[dict[str, Any]] = []
    for ep in eps:
        obj = ep.load()
        source_label = f"entry_point:{ep.name}"
        if isinstance(obj, dict):
            for fn_name, fn in obj.items():
                if callable(fn):
                    loaded.append(register_plugin_function(fn_name, fn, source=source_label))
        elif callable(obj):
            # Support register-hook style entry points named 'register' or returning a dict
            if getattr(ep, "name", "") == "register":
                def _bound_reg(name: str, fn: Callable[..., Any], description: str = "", category: str = "Custom") -> dict[str, Any]:
                    info = register_plugin_function(name, fn, description=description, category=category, source=source_label)
                    loaded.append(info)
                    return info

                res = obj(_bound_reg)
                if isinstance(res, dict):
                    for fn_name, fn in res.items():
                        if callable(fn):
                            loaded.append(register_plugin_function(fn_name, fn, source=source_label))
            else:
                meta = getattr(obj, "_openmath_plugin_meta", None) or {}
                fn_name = str(meta.get("name") or ep.name)
                loaded.append(
                    register_plugin_function(
                        fn_name,
                        obj,
                        description=str(meta.get("description") or ""),
                        category=str(meta.get("category") or "Custom"),
                        source=source_label,
                    )
                )
        elif hasattr(obj, "OPENMATH_PLUGINS") or hasattr(obj, "register"):
            loaded.extend(_register_from_module(obj, source_label=source_label))
    return loaded


def format_plugins_table(plugins: list[dict[str, Any]] | None = None) -> str:
    """Format registered plugins as a readable plain-text table for CLI output."""
    items = list_plugins() if plugins is None else plugins
    if not items:
        return "No OpenMath plugins currently registered."
    lines = [
        f"OpenMath registered plugins ({len(items)}):",
        f"{'Name':<24} {'Category':<16} {'Source':<22} Description",
        "-" * 86,
    ]
    for p in items:
        lines.append(
            f"{str(p['name']):<24} {str(p['category']):<16} {str(p['source']):<22} {str(p['description'])}"
        )
    return "\n".join(lines)
