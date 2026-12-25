"""Bidirectional parametric bridge between OpenMath and KOMPAS-3D (.m3d / .a3d) via Windows COM API.

Supports:
- KOMPAS-3D API 7 (`Kompas.Application.7`, `IKompasDocument3D`, `IPart7`, `IVariable7`)
- KOMPAS-3D API 5 (`Kompas.Application.5`, `ksDocument3D`, `ksPart`, `ksVariableCollection`)
- Dependency injection (`com_adapter` or `com_client_factory`) for 100% deterministic CI testing
  on Linux and Windows without an installed KOMPAS-3D instance.
- Graceful diagnostics when running on Linux or when `pywin32` / KOMPAS-3D is not installed.
"""

from __future__ import annotations

import importlib
import math
import pathlib
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from openmath.cad.base import (
    CadBridge,
    CadDocumentError,
    CadParameter,
    CadSyncReport,
    CadUnavailableError,
    convert_parameter_for_cad,
    extract_unit_from_comment,
    normalize_cad_parameters,
)
from openmath.units import format_unit_short

# KOMPAS-3D API 5 constant: top part of a .m3d part or .a3d assembly
KOMPAS_API5_TOP_PART = -1
# KOMPAS-3D API 7 close mode: do not prompt/save changes on Close()
KOMPAS_API7_DO_NOT_SAVE_CHANGES = 0


@dataclass(slots=True)
class KompasRawVariable:
    """Low-level variable record fetched from KOMPAS-3D COM API."""

    name: str
    value: float
    expression: str = ""
    note: str = ""
    external: bool = True
    component_path: str = ""

    @property
    def qualified_name(self) -> str:
        return f"{self.component_path}.{self.name}" if self.component_path else self.name


class KompasComAdapter(Protocol):
    """Adapter protocol isolating KOMPAS-3D COM operations for clean testing."""

    @property
    def mode_name(self) -> str: ...

    def is_available(self) -> bool: ...

    def diagnostics(self) -> dict[str, Any]: ...

    def read_raw_variables(
        self,
        doc_path: pathlib.Path,
        *,
        external_only: bool = True,
        recursive: bool = False,
    ) -> list[KompasRawVariable]: ...

    def write_raw_variables(
        self,
        doc_path: pathlib.Path,
        updates: Mapping[str, float],
        *,
        external_only: bool = True,
        rebuild: bool = True,
        save: bool = False,
        overwrite_expressions: bool = True,
        recursive: bool = False,
    ) -> dict[str, Any]: ...


def _load_win32com_client() -> Any | None:
    """Lazy-import win32com.client without making pywin32 a hard dependency."""
    try:
        return importlib.import_module("win32com.client")
    except Exception:
        return None


def _default_com_connect(prog_id: str) -> Any:
    """Connect to a running KOMPAS-3D COM server or start one via Dispatch."""
    if sys.platform != "win32":
        raise CadUnavailableError(
            "KOMPAS-3D COM API is only available on Windows (win32). "
            "Use FreeCADBridge (.FCStd) or JSON manifest on Linux."
        )
    win32_client = _load_win32com_client()
    if win32_client is None:
        raise CadUnavailableError(
            "Python package 'pywin32' (win32com.client) is not installed. "
            "Install pywin32 on Windows to connect to KOMPAS-3D COM API."
        )
    try:
        pythoncom = importlib.import_module("pythoncom")
        pythoncom.CoInitialize()
    except Exception:
        pass

    try:
        return win32_client.GetActiveObject(prog_id)
    except Exception:
        try:
            return win32_client.Dispatch(prog_id)
        except Exception as exc:
            raise CadUnavailableError(
                f"Unable to connect to KOMPAS-3D COM server '{prog_id}': {exc}. "
                "Verify that KOMPAS-3D is installed and COM classes are registered."
            ) from exc


def _iter_com_collection(collection: Any) -> list[Any]:
    """Normalize KOMPAS-3D COM collections (tuple/list, Count/Item, or GetCount/GetByIndex)."""
    if collection is None:
        return []
    if isinstance(collection, (list, tuple)):
        return list(collection)
    if hasattr(collection, "GetCount") and hasattr(collection, "GetByIndex"):
        count = int(collection.GetCount())
        return [collection.GetByIndex(i) for i in range(count)]
    if hasattr(collection, "Count") and hasattr(collection, "Item"):
        count = int(collection.Count)
        items = []
        for i in range(count):
            items.append(collection.Item(i))
        return items
    try:
        return list(collection)
    except Exception:
        return []


def _get_part7_variables(part: Any, external_only: bool) -> list[Any]:
    """Fetch IVariable7 collection from KOMPAS-3D IPart7 across COM binding variants."""
    raw = None
    if hasattr(part, "Variables"):
        attr = getattr(part, "Variables")
        if callable(attr):
            raw = attr(bool(external_only))
        else:
            try:
                raw = attr[bool(external_only)]
            except Exception:
                raw = attr
    elif hasattr(part, "GetVariables"):
        raw = part.GetVariables(bool(external_only))
    return _iter_com_collection(raw)


def _get_part7_subparts(part: Any) -> list[Any]:
    """Fetch immediate child IPart7 components of an assembly part."""
    raw = None
    if hasattr(part, "Parts"):
        attr = getattr(part, "Parts")
        raw = attr() if callable(attr) else attr
    elif hasattr(part, "PartsEx"):
        try:
            raw = part.PartsEx(0)
        except Exception:
            raw = None
    return _iter_com_collection(raw)


def _part_label(part: Any, fallback_index: int) -> str:
    """Resolve stable component label for qualified subassembly variable names."""
    for attr in ("Name", "name", "Marking", "marking"):
        val = str(getattr(part, attr, "") or "").strip()
        if val:
            return val
    return f"Part{fallback_index}"


def _walk_part7_tree(
    root_part: Any,
    *,
    recursive: bool,
    max_depth: int = 16,
) -> list[tuple[str, Any]]:
    """Return list of (component_path, part_obj) starting with ('', root_part)."""
    result: list[tuple[str, Any]] = [("", root_part)]
    if not recursive:
        return result

    visited: set[int] = {id(root_part)}

    def _visit(parent: Any, prefix: str, depth: int) -> None:
        if depth >= max_depth:
            return
        name_counts: dict[str, int] = {}
        for idx, child in enumerate(_get_part7_subparts(parent), start=1):
            if child is None or id(child) in visited:
                continue
            visited.add(id(child))
            base = _part_label(child, idx)
            count = name_counts.get(base, 0) + 1
            name_counts[base] = count
            seg = base if count == 1 else f"{base}_{count}"
            cpath = f"{prefix}/{seg}" if prefix else seg
            result.append((cpath, child))
            _visit(child, cpath, depth + 1)

    _visit(root_part, "", 0)
    return result


def _walk_doc5_parts(doc3d: Any, top_part: Any, *, recursive: bool, max_parts: int = 256) -> list[tuple[str, Any]]:
    """Return list of (component_path, ksPart) for KOMPAS-3D API 5 (.m3d/.a3d)."""
    result: list[tuple[str, Any]] = [("", top_part)]
    if not recursive:
        return result

    visited: set[int] = {id(top_part)}
    name_counts: dict[str, int] = {}

    for idx in range(max_parts):
        try:
            sub = doc3d.GetPart(idx)
        except Exception:
            break
        if sub is None:
            break
        if id(sub) in visited:
            continue
        visited.add(id(sub))
        base = _part_label(sub, idx + 1)
        count = name_counts.get(base, 0) + 1
        name_counts[base] = count
        seg = base if count == 1 else f"{base}_{count}"
        result.append((seg, sub))

    return result


def _extract_var7_record(var: Any, *, component_path: str = "") -> KompasRawVariable:
    name = str(getattr(var, "Name", "") or "").strip()
    value = float(getattr(var, "Value", 0.0))
    expression = str(getattr(var, "Expression", "") or "").strip()
    note = str(getattr(var, "Note", "") or getattr(var, "ParameterNote", "") or "").strip()
    external = bool(getattr(var, "External", True))
    return KompasRawVariable(
        name=name,
        value=value,
        expression=expression,
        note=note,
        external=external,
        component_path=component_path,
    )


def _extract_var5_record(var: Any, *, component_path: str = "") -> KompasRawVariable:
    name = str(getattr(var, "name", getattr(var, "Name", "")) or "").strip()
    value = float(getattr(var, "value", getattr(var, "Value", 0.0)))
    expression = str(getattr(var, "expression", getattr(var, "Expression", "")) or "").strip()
    note = str(getattr(var, "note", getattr(var, "Note", "")) or "").strip()
    external = bool(getattr(var, "external", getattr(var, "External", True)))
    return KompasRawVariable(
        name=name,
        value=value,
        expression=expression,
        note=note,
        external=external,
        component_path=component_path,
    )


def _looks_like_formula(expr: str) -> bool:
    """Return True if a KOMPAS variable expression is a formula rather than a literal number."""
    s = (expr or "").strip()
    if not s:
        return False
    try:
        float(s.replace(",", "."))
        return False
    except ValueError:
        return True


class Win32KompasAdapter:
    """COM adapter supporting KOMPAS-3D API 7 (`Kompas.Application.7`) and API 5 (`Kompas.Application.5`)."""

    def __init__(
        self,
        *,
        api_version: Literal["auto", "7", "5"] = "auto",
        com_client_factory: Callable[[str], Any] | None = None,
        visible: bool = False,
        close_after: bool = True,
    ) -> None:
        self.api_version = api_version
        self._com_client_factory = com_client_factory
        self.visible = visible
        self.close_after = close_after
        self._last_mode = f"com-api-{api_version}"

    @property
    def mode_name(self) -> str:
        return self._last_mode

    def _connect(self, prog_id: str) -> Any:
        factory = self._com_client_factory or _default_com_connect
        return factory(prog_id)

    def _probe_prog_id(self, prog_id: str) -> bool:
        if self._com_client_factory is not None:
            try:
                return self._com_client_factory(prog_id) is not None
            except Exception:
                return False
        if sys.platform != "win32":
            return False
        if _load_win32com_client() is None:
            return False
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, prog_id):
                return True
        except Exception:
            return False

    def is_available(self) -> bool:
        if self.api_version in ("auto", "7") and self._probe_prog_id("Kompas.Application.7"):
            return True
        if self.api_version in ("auto", "5") and self._probe_prog_id("Kompas.Application.5"):
            return True
        return False

    def diagnostics(self) -> dict[str, Any]:
        pywin32_ok = _load_win32com_client() is not None
        api7_ok = self._probe_prog_id("Kompas.Application.7")
        api5_ok = self._probe_prog_id("Kompas.Application.5")
        hint = "OK"
        if self._com_client_factory is None:
            if sys.platform != "win32":
                hint = (
                    "KOMPAS-3D COM API requires Windows. "
                    "On Linux (Astra Linux / RED OS / Ubuntu) use FreeCADBridge (.FCStd) or JSON manifest."
                )
            elif not pywin32_ok:
                hint = "Install pywin32 (`pip install pywin32`) to enable KOMPAS-3D COM automation."
            elif not (api7_ok or api5_ok):
                hint = (
                    "KOMPAS-3D COM classes ('Kompas.Application.7' / 'Kompas.Application.5') "
                    "are not registered on this machine."
                )
        return {
            "platform": sys.platform,
            "custom_factory": self._com_client_factory is not None,
            "pywin32_installed": pywin32_ok,
            "kompas_api7_registered": api7_ok,
            "kompas_api5_registered": api5_ok,
            "api_version": self.api_version,
            "hint": hint,
        }

    def _select_api_order(self) -> list[Literal["7", "5"]]:
        if self.api_version == "7":
            return ["7"]
        if self.api_version == "5":
            return ["5"]
        return ["7", "5"]

    def read_raw_variables(
        self,
        doc_path: pathlib.Path,
        *,
        external_only: bool = True,
        recursive: bool = False,
    ) -> list[KompasRawVariable]:
        last_exc: Exception | None = None
        for ver in self._select_api_order():
            try:
                if ver == "7":
                    res = self._read_api7(doc_path, external_only=external_only, recursive=recursive)
                    self._last_mode = "com-api-7"
                    return res
                res = self._read_api5(doc_path, external_only=external_only, recursive=recursive)
                self._last_mode = "com-api-5"
                return res
            except CadDocumentError:
                raise
            except Exception as exc:
                last_exc = exc
                continue
        raise CadUnavailableError(
            f"Failed to read KOMPAS-3D document '{doc_path}' via COM API: {last_exc}"
        ) from last_exc

    def write_raw_variables(
        self,
        doc_path: pathlib.Path,
        updates: Mapping[str, float],
        *,
        external_only: bool = True,
        rebuild: bool = True,
        save: bool = False,
        overwrite_expressions: bool = True,
        recursive: bool = False,
    ) -> dict[str, Any]:
        last_exc: Exception | None = None
        for ver in self._select_api_order():
            try:
                if ver == "7":
                    res = self._write_api7(
                        doc_path,
                        updates,
                        external_only=external_only,
                        rebuild=rebuild,
                        save=save,
                        overwrite_expressions=overwrite_expressions,
                        recursive=recursive,
                    )
                    self._last_mode = "com-api-7"
                    return res
                res = self._write_api5(
                    doc_path,
                    updates,
                    external_only=external_only,
                    rebuild=rebuild,
                    save=save,
                    overwrite_expressions=overwrite_expressions,
                    recursive=recursive,
                )
                self._last_mode = "com-api-5"
                return res
            except CadDocumentError:
                raise
            except Exception as exc:
                last_exc = exc
                continue
        raise CadUnavailableError(
            f"Failed to update KOMPAS-3D document '{doc_path}' via COM API: {last_exc}"
        ) from last_exc

    # --- API 7 implementation ---

    def _open_doc7(self, app7: Any, doc_path: pathlib.Path, *, read_only: bool) -> Any:
        docs = getattr(app7, "Documents", None)
        if docs is None:
            raise CadDocumentError("KOMPAS API 7 application object exposes no 'Documents' collection")
        doc = docs.Open(str(doc_path), bool(self.visible), bool(read_only))
        if doc is None:
            raise CadDocumentError(f"KOMPAS-3D API 7 could not open document: {doc_path}")
        return doc

    def _close_doc7(self, doc: Any) -> None:
        if not self.close_after or doc is None:
            return
        try:
            doc.Close(KOMPAS_API7_DO_NOT_SAVE_CHANGES)
        except Exception:
            try:
                doc.Close()
            except Exception:
                pass

    def _read_api7(
        self,
        doc_path: pathlib.Path,
        *,
        external_only: bool,
        recursive: bool = False,
    ) -> list[KompasRawVariable]:
        app7 = self._connect("Kompas.Application.7")
        doc = self._open_doc7(app7, doc_path, read_only=True)
        try:
            top_part = getattr(doc, "TopPart", None)
            if top_part is None:
                raise CadDocumentError(
                    f"KOMPAS-3D document '{doc_path.name}' does not expose TopPart (expected .m3d or .a3d)"
                )
            records: list[KompasRawVariable] = []
            for cpath, part in _walk_part7_tree(top_part, recursive=recursive):
                for var in _get_part7_variables(part, external_only):
                    rec = _extract_var7_record(var, component_path=cpath)
                    if not rec.name:
                        continue
                    if external_only and not rec.external:
                        continue
                    records.append(rec)
            return records
        finally:
            self._close_doc7(doc)

    def _write_api7(
        self,
        doc_path: pathlib.Path,
        updates: Mapping[str, float],
        *,
        external_only: bool,
        rebuild: bool,
        save: bool,
        overwrite_expressions: bool,
        recursive: bool = False,
    ) -> dict[str, Any]:
        app7 = self._connect("Kompas.Application.7")
        doc = self._open_doc7(app7, doc_path, read_only=False)
        updated: list[str] = []
        skipped: list[str] = []
        warnings: list[str] = []
        rebuilt = False
        saved = False
        try:
            top_part = getattr(doc, "TopPart", None)
            if top_part is None:
                raise CadDocumentError(
                    f"KOMPAS-3D document '{doc_path.name}' does not expose TopPart (expected .m3d or .a3d)"
                )
            part_tree = _walk_part7_tree(top_part, recursive=recursive)
            by_qname: dict[str, tuple[Any, Any]] = {}
            parts_by_cpath: dict[str, Any] = {}
            for cpath, part in part_tree:
                parts_by_cpath[cpath] = part
                for var in _get_part7_variables(part, external_only):
                    rec = _extract_var7_record(var, component_path=cpath)
                    if rec.name and (not external_only or rec.external):
                        by_qname[rec.qualified_name] = (var, part)

            touched_parts: list[Any] = []
            missing: list[str] = []
            for qname, new_val in updates.items():
                entry = by_qname.get(qname)
                var = entry[0] if entry else None
                owner_part = entry[1] if entry else None

                if var is None:
                    # Fallback direct lookup via IPart7.Variable
                    if "." in qname and recursive:
                        cpath, local_name = qname.rsplit(".", 1)
                        cand_part = parts_by_cpath.get(cpath)
                    else:
                        local_name = qname
                        cand_part = top_part
                    if cand_part is not None and hasattr(cand_part, "Variable"):
                        try:
                            var = cand_part.Variable(bool(external_only), local_name)
                            owner_part = cand_part
                        except Exception:
                            var = None

                if var is None:
                    missing.append(qname)
                    continue
                expr = str(getattr(var, "Expression", "") or "").strip()
                if _looks_like_formula(expr) and not overwrite_expressions:
                    skipped.append(qname)
                    warnings.append(
                        f"Variable '{qname}' is driven by formula '{expr}'; skipped (overwrite_expressions=False)."
                    )
                    continue
                if not math.isfinite(float(new_val)):
                    skipped.append(qname)
                    warnings.append(f"Variable '{qname}' has non-finite value {new_val!r}; skipped.")
                    continue
                var.Value = float(new_val)
                if hasattr(var, "Expression"):
                    try:
                        var.Expression = f"{float(new_val):.12g}"
                    except Exception:
                        pass
                updated.append(qname)
                if owner_part is not None and owner_part is not top_part and owner_part not in touched_parts:
                    touched_parts.append(owner_part)

            if rebuild and updated:
                for sub_part in touched_parts:
                    if hasattr(sub_part, "RebuildModel"):
                        sub_part.RebuildModel(True)
                if hasattr(top_part, "RebuildModel"):
                    top_part.RebuildModel(True)
                    rebuilt = True
                elif hasattr(doc, "RebuildDocument"):
                    doc.RebuildDocument()
                    rebuilt = True

            if save and updated:
                if hasattr(doc, "Save"):
                    doc.Save()
                    saved = True

            after_vars: list[KompasRawVariable] = []
            for cpath, part in part_tree:
                for v in _get_part7_variables(part, external_only):
                    rec = _extract_var7_record(v, component_path=cpath)
                    if rec.name and (not external_only or rec.external):
                        after_vars.append(rec)
            return {
                "updated": updated,
                "skipped": skipped,
                "missing": missing,
                "rebuilt": rebuilt,
                "saved": saved,
                "warnings": warnings,
                "variables": after_vars,
            }
        finally:
            self._close_doc7(doc)

    # --- API 5 implementation ---

    def _open_doc5(self, app5: Any, doc_path: pathlib.Path, *, read_only: bool) -> Any:
        doc3d = app5.Document3D()
        if doc3d is None or not doc3d.Open(str(doc_path), bool(read_only)):
            raise CadDocumentError(f"KOMPAS-3D API 5 could not open document: {doc_path}")
        return doc3d

    def _close_doc5(self, doc3d: Any) -> None:
        if not self.close_after or doc3d is None:
            return
        try:
            doc3d.close()
        except Exception:
            try:
                doc3d.Close()
            except Exception:
                pass

    def _read_api5(
        self,
        doc_path: pathlib.Path,
        *,
        external_only: bool,
        recursive: bool = False,
    ) -> list[KompasRawVariable]:
        app5 = self._connect("Kompas.Application.5")
        doc3d = self._open_doc5(app5, doc_path, read_only=True)
        try:
            top_part = doc3d.GetPart(KOMPAS_API5_TOP_PART)
            if top_part is None:
                raise CadDocumentError(f"KOMPAS-3D API 5 returned empty TopPart for {doc_path}")
            records: list[KompasRawVariable] = []
            for cpath, part in _walk_doc5_parts(doc3d, top_part, recursive=recursive):
                vcol = part.VariableCollection()
                if hasattr(vcol, "refresh"):
                    vcol.refresh()
                for var in _iter_com_collection(vcol):
                    rec = _extract_var5_record(var, component_path=cpath)
                    if not rec.name:
                        continue
                    if external_only and not rec.external:
                        continue
                    records.append(rec)
            return records
        finally:
            self._close_doc5(doc3d)

    def _write_api5(
        self,
        doc_path: pathlib.Path,
        updates: Mapping[str, float],
        *,
        external_only: bool,
        rebuild: bool,
        save: bool,
        overwrite_expressions: bool,
        recursive: bool = False,
    ) -> dict[str, Any]:
        app5 = self._connect("Kompas.Application.5")
        doc3d = self._open_doc5(app5, doc_path, read_only=False)
        updated: list[str] = []
        skipped: list[str] = []
        missing: list[str] = []
        warnings: list[str] = []
        rebuilt = False
        saved = False
        try:
            top_part = doc3d.GetPart(KOMPAS_API5_TOP_PART)
            if top_part is None:
                raise CadDocumentError(f"KOMPAS-3D API 5 returned empty TopPart for {doc_path}")
            parts_list = _walk_doc5_parts(doc3d, top_part, recursive=recursive)
            by_qname: dict[str, tuple[Any, Any]] = {}
            vcols_by_cpath: dict[str, tuple[Any, Any]] = {}

            for cpath, part in parts_list:
                vcol = part.VariableCollection()
                if hasattr(vcol, "refresh"):
                    vcol.refresh()
                vcols_by_cpath[cpath] = (vcol, part)
                for var in _iter_com_collection(vcol):
                    rec = _extract_var5_record(var, component_path=cpath)
                    if rec.name and (not external_only or rec.external):
                        by_qname[rec.qualified_name] = (var, part)

            touched_parts: list[Any] = []
            for qname, new_val in updates.items():
                entry = by_qname.get(qname)
                var = entry[0] if entry else None
                owner_part = entry[1] if entry else None
                if var is None:
                    if "." in qname and recursive:
                        cpath, local_name = qname.rsplit(".", 1)
                    else:
                        cpath, local_name = "", qname
                    vc_entry = vcols_by_cpath.get(cpath)
                    if vc_entry is not None and hasattr(vc_entry[0], "GetByName"):
                        try:
                            var = vc_entry[0].GetByName(local_name, bool(external_only), True)
                            owner_part = vc_entry[1]
                        except Exception:
                            var = None
                if var is None:
                    missing.append(qname)
                    continue
                expr = str(getattr(var, "expression", "") or "").strip()
                if _looks_like_formula(expr) and not overwrite_expressions:
                    skipped.append(qname)
                    warnings.append(
                        f"Variable '{qname}' is driven by formula '{expr}'; skipped (overwrite_expressions=False)."
                    )
                    continue
                if not math.isfinite(float(new_val)):
                    skipped.append(qname)
                    warnings.append(f"Variable '{qname}' has non-finite value {new_val!r}; skipped.")
                    continue
                var.value = float(new_val)
                if hasattr(var, "expression"):
                    try:
                        var.expression = f"{float(new_val):.12g}"
                    except Exception:
                        pass
                updated.append(qname)
                if owner_part is not None and owner_part is not top_part and owner_part not in touched_parts:
                    touched_parts.append(owner_part)

            if rebuild and updated:
                for sub_part in touched_parts:
                    if hasattr(sub_part, "RebuildModel"):
                        sub_part.RebuildModel()
                if hasattr(top_part, "RebuildModel"):
                    top_part.RebuildModel()
                if hasattr(doc3d, "RebuildDocument"):
                    doc3d.RebuildDocument()
                rebuilt = True

            if save and updated:
                if hasattr(doc3d, "Save"):
                    doc3d.Save()
                    saved = True

            after_vars: list[KompasRawVariable] = []
            for cpath, (vcol, _part) in vcols_by_cpath.items():
                if hasattr(vcol, "refresh"):
                    vcol.refresh()
                for v in _iter_com_collection(vcol):
                    rec = _extract_var5_record(v, component_path=cpath)
                    if rec.name and (not external_only or rec.external):
                        after_vars.append(rec)
            return {
                "updated": updated,
                "skipped": skipped,
                "missing": missing,
                "rebuilt": rebuilt,
                "saved": saved,
                "warnings": warnings,
                "variables": after_vars,
            }
        finally:
            self._close_doc5(doc3d)


class Kompas3DBridge(CadBridge):
    """Bidirectional OpenMath <-> KOMPAS-3D bridge for .m3d parts and .a3d assemblies."""

    backend_name = "kompas3d"
    supported_extensions = (".m3d", ".a3d")

    def __init__(
        self,
        *,
        com_adapter: KompasComAdapter | None = None,
        com_client_factory: Callable[[str], Any] | None = None,
        api_version: Literal["auto", "7", "5"] = "auto",
        external_only: bool = True,
        recursive: bool = False,
        default_length_unit: str = "mm",
        default_angle_unit: str = "deg",
        unit_map: Mapping[str, str] | None = None,
        visible: bool = False,
        close_after: bool = True,
        overwrite_expressions: bool = True,
    ) -> None:
        self._adapter: KompasComAdapter = com_adapter or Win32KompasAdapter(
            api_version=api_version,
            com_client_factory=com_client_factory,
            visible=visible,
            close_after=close_after,
        )
        self.external_only = external_only
        self.recursive = recursive
        self.default_length_unit = default_length_unit
        self.default_angle_unit = default_angle_unit
        self.unit_map: dict[str, str] = dict(unit_map or {})
        self.overwrite_expressions = overwrite_expressions

    def is_available(self) -> bool:
        return self._adapter.is_available()

    def diagnostics(self) -> dict[str, Any]:
        info = super().diagnostics()
        info.update(self._adapter.diagnostics())
        return info

    def _validate_doc_path(self, doc_path: str | pathlib.Path) -> pathlib.Path:
        p = pathlib.Path(doc_path).resolve()
        if p.suffix.lower() not in self.supported_extensions:
            raise CadDocumentError(
                f"Unsupported KOMPAS-3D extension '{p.suffix}'. Expected one of {self.supported_extensions}."
            )
        return p

    def _resolve_unit_for_read(
        self,
        rec: KompasRawVariable,
        merged_unit_map: Mapping[str, str],
    ) -> str:
        explicit = (
            merged_unit_map.get(rec.qualified_name, "").strip()
            or merged_unit_map.get(rec.name, "").strip()
        )
        if explicit:
            return format_unit_short(explicit)
        return extract_unit_from_comment(rec.note)

    def read_variables(
        self,
        doc_path: str | pathlib.Path,
        *,
        unit_map: Mapping[str, str] | None = None,
        recursive: bool | None = None,
    ) -> list[CadParameter]:
        p = self._validate_doc_path(doc_path)
        merged_units = {**self.unit_map, **dict(unit_map or {})}
        use_recursive = self.recursive if recursive is None else bool(recursive)
        raw_vars = self._adapter.read_raw_variables(
            p,
            external_only=self.external_only,
            recursive=use_recursive,
        )
        params: list[CadParameter] = []
        for rec in raw_vars:
            if not rec.name:
                continue
            unit = self._resolve_unit_for_read(rec, merged_units)
            params.append(
                CadParameter(
                    name=rec.qualified_name,
                    value=float(rec.value),
                    unit=unit,
                    comment=rec.note,
                    expression=rec.expression,
                    external=rec.external,
                    read_only=_looks_like_formula(rec.expression) and not self.overwrite_expressions,
                )
            )
        return params

    def write_variables(
        self,
        doc_path: str | pathlib.Path,
        params: Sequence[CadParameter] | Mapping[str, Any],
        *,
        rebuild: bool = True,
        save: bool = False,
        unit_map: Mapping[str, str] | None = None,
        recursive: bool | None = None,
    ) -> CadSyncReport:
        p = self._validate_doc_path(doc_path)
        merged_units = {**self.unit_map, **dict(unit_map or {})}
        normalized = normalize_cad_parameters(params)
        use_recursive = self.recursive if recursive is None else bool(recursive)

        # Read existing variable comments first so bracketed units like '[м]' or '[град]' are honored.
        existing_notes: dict[str, str] = {}
        try:
            existing = self._adapter.read_raw_variables(
                p,
                external_only=self.external_only,
                recursive=use_recursive,
            )
            for rec in existing:
                existing_notes[rec.qualified_name] = rec.note
        except CadUnavailableError:
            raise
        except Exception:
            existing_notes = {}

        converted_params: list[CadParameter] = []
        updates: dict[str, float] = {}
        for param in normalized:
            target_unit = merged_units.get(param.name, "").strip()
            if not target_unit and param.name in existing_notes:
                target_unit = extract_unit_from_comment(existing_notes[param.name])
            conv = convert_parameter_for_cad(
                param,
                target_unit=target_unit,
                default_length_unit=self.default_length_unit,
                default_angle_unit=self.default_angle_unit,
            )
            converted_params.append(conv)
            updates[conv.name] = float(conv.value)

        outcome = self._adapter.write_raw_variables(
            p,
            updates,
            external_only=self.external_only,
            rebuild=rebuild,
            save=save,
            overwrite_expressions=self.overwrite_expressions,
            recursive=use_recursive,
        )

        return CadSyncReport(
            backend=self.backend_name,
            document=str(p),
            direction="export",
            mode=self._adapter.mode_name,
            updated=list(outcome.get("updated") or []),
            skipped=list(outcome.get("skipped") or []),
            missing_in_target=list(outcome.get("missing") or []),
            rebuilt=bool(outcome.get("rebuilt", False)),
            saved=bool(outcome.get("saved", False)),
            parameters=converted_params,
            warnings=list(outcome.get("warnings") or []),
        )
