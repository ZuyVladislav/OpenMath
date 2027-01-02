"""Automatic Engineering Design Checks summary extractor (`openmath checks` / `POST /api/checks`).

Inspects an evaluated OpenMath ``Worksheet`` and extracts all normative verification checks:
1. Explicit inequality expressions (`<=`, `<`, `>=`, `>`, `≤`, `≥`)
2. Conditional verdict formulas (`if_cond(..., "OK"/"ГОДЕН", ...)`)
3. Utilization ratio outputs (`util_*`, `k_isp*`) where ``0 <= value <= 1.0``
4. Safety factor outputs (`k_safety*`, `k_def*`, `k_H*`, `k_F*`, `k_z*`, `k_sf*`, `SF*`, `FOS*`) where ``value >= 1.0``

Zero external or GPL dependencies.
"""

from __future__ import annotations

import math
import pathlib
import re
from typing import Any, Literal
import unicodedata

from pydantic import BaseModel, Field

from openmath.batch import load_template
from openmath.engine.evaluator import (
    canonicalize_expression_unicode,
    canonicalize_identifier,
    evaluate_worksheet,
)
from openmath.models import Region, Worksheet

_INEQ_RE = re.compile(r"(<=|>=|≤|≥|<|>)")
_IDENT_CONT_CLASS = r"\w\u0300-\u036f\u0483-\u0489\u20d0-\u20ff"
_LHS_RE = re.compile(rf"^\s*([^\W\d][{_IDENT_CONT_CLASS}]*)\s*:=", re.UNICODE)
_FN_DEF_RE = re.compile(rf"^\s*[^\W\d][{_IDENT_CONT_CLASS}]*\s*\([^)]*\)\s*:=", re.UNICODE)

_UTIL_PREFIXES = ("util", "k_isp", "eta_load", "load_ratio")
_EXPLICIT_SAFETY_PREFIXES = (
    "k_safety",
    "k_zap",
    "k_sf",
    "n_safety",
    "fos",
    "safety_factor",
)
_CONTEXT_SAFETY_PREFIXES = (
    "k_def",
    "k_st",
    "k_z",
    "sf_",
)
_EXACT_OR_UNDERSCORE_SAFETY = ("k_h", "k_f", "sf")
_VERDICT_NAMES = (
    "verdict",
    "state",
    "status",
    "check",
    "conclusion",
    "result_check",
    "ok",
    "pass",
    "вывод",
    "заключение",
    "проверка",
    "статус",
    "итог",
)

# Partial / caveat / conditional / subset / zero-margin / doubtful / hedging qualifiers
# that ALWAYS disqualify a positive-looking verdict from ever becoming PASS.
_QUALIFIED_FAIL_RE = re.compile(
    r"(?<!\w)("
    r"частичн\w*|неполн\w*|не\s+полностью|не\s+в\s+полной\s+мере|лишь\s+частичн\w*|"
    r"в\s+основном|почти|практически|преимущественно|отчасти|местами|локально|в\s+целом|"
    r"формально|временно|на\s+грани|с\s+натяжк\w*|с\s+трудом|допущен\w*|"
    r"без\s+(?:учет\w*|учёт\w*|проверк\w*|расчет\w*|расчёт\w*)|"
    r"кроме|за\s+исключением|исключая|не\s+считая|помимо|с\s+оговорк\w*|"
    r"при\s+условии|если|в\s+случае|при\s+наличии|после\s+усилен\w*|"
    r"только|лишь|всего|для\s+части|на\s+части|в\s+части|"
    r"(?:для\s+)?\d+\s+из\s+\d+|(?:для\s+)?(?:одного|одной|одном|двух|трех|трёх|части|некоторых|отдельных)\s+из|"
    r"из\s+(?:\d+|двух|трех|трёх|четырех|четырёх|пяти|шести|семи|восьми|девяти|десяти|нескольких)|"
    r"вряд\s+ли|едва\s+ли|сомнительн\w*|условн\w*|предварительн\w*|ориентировочн\w*|под\s+вопросом|"
    r"требует\w*|усилен\w*|доработк\w*|перерасчет\w*|"
    r"но|однако|хотя|"
    r"partially|partial|incomplete|unlikely|doubtful|questionable|conditionally|conditional|"
    r"mostly|almost|nearly|largely|mainly|barely|marginally|borderline|temporarily|nominally|formally|locally|"
    r"assuming|assumption\w*|on\s+paper|"
    r"preliminary|tentative|contingent|provided|unless|except|excluding|apart\s+from|other\s+than|"
    r"only|but|however|although|caveat\w*|subject\s+to|requires?|needs?|pending|reinforc\w*|"
    r"for\s+\d+\s+of|\d+\s+of\s+\d+|one\s+of|for\s+some|subset\s+of|"
    r"запас\w*\s+(?:отсутств\w*|нет|равен\s+0|нулев\w*)|"
    r"(?:отсутств\w*|нет|без)\s+запас\w*|"
    r"no\s+(?:safety\s+)?margin|zero\s+margin|without\s+margin"
    r")(?!\w)",
    re.IGNORECASE,
)
_PARTIAL_PCT_RE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*%",
    re.IGNORECASE,
)
# Strict unconditional PASS grammar (closed whitelist, zero arbitrary prefix words!):
# Only explicit domain subjects (no modal/hedging/conditional/adverbial prefixes) followed by a canonical affirmative predicate.
_ALLOWED_RU_SUBJECTS = (
    r"(?:"
    r"прочность|устойчивость|жесткость|жёсткость|прогиб|перемещение|перемещения|"
    r"условие|условия|требование|требования|проверка|расчет|расчёт|критерий|"
    r"сечение|элемент|узел|конструкция|балка|колонна|плита|фундамент|свая|стержень|стойка|ферма|рама|"
    r"шов|сварной\s+шов|болт|болтовое\s+соединение|соединение|опора|фланец|вал|ось|подшипник|"
    r"труба|трубопровод|сосуд|обечайка|днище|резервуар|корпус|деталь|изделие|"
    r"напряжение|напряжения|нагрузка|деформация|деформации|трещиностойкость|выносливость|герметичность|"
    r"несущая\s+способность|местная\s+устойчивость|общая\s+устойчивость|огнестойкость|"
    r"результат|статус|итог|заключение|вывод"
    r")"
    r"(?:\s+(?:сечения|элемента|конструкции|балки|колонны|плиты|узла|соединения|шва|болта|опоры|вала|трубы|сосуда|"
    r"прочности|устойчивости|жесткости|жёсткости|прогиба|трещиностойкости|выносливости|несущей\s+способности))?"
    r"(?:\s*(?:№\s*)?[a-zа-яё0-9_-]{1,8})?"
)
_ALLOWED_EN_SUBJECTS = (
    r"(?:"
    r"(?:the\s+)?"
    r"(?:strength|stability|stiffness|deflection|displacement|stress|strain|section|member|beam|column|slab|"
    r"joint|connection|weld|bolt|support|flange|shaft|bearing|pipe|vessel|load|capacity|bearing\s+capacity|"
    r"condition|requirement|requirements|design|check|design\s+check|strength\s+check|stability\s+check|"
    r"deflection\s+check|verification|criterion|criteria|status|result|verdict)"
    r"(?:\s*(?:#\s*)?[a-z0-9_-]{1,8})?"
    r"(?:\s+(?:is|are))?"
    r")"
)
_UNCONDITIONAL_PASS_SENTENCE_RE = re.compile(
    r"^\s*(?:"
    r"(?:(?:" + _ALLOWED_RU_SUBJECTS + r")\s+)?"
    r"(?:"
    r"годен|годна|годно|"
    r"проходит|пройден[ао]?|"
    r"выполнен[оа]?|"
    r"обеспечен[ао]?|"
    r"допустим[оа]?|"
    r"удовлетворяет(?:\s+(?:требованиям|нормам|условию|условиям))?|"
    r"соответствует(?:\s+(?:требованиям|нормам|гост|сп|снип))?|"
    r"в\s+пределах\s+норм[ы]?|в\s+норме"
    r")"
    r"(?:\s+(?:полностью|на\s+100\s*%|100\s*%))?"
    r"|"
    r"(?:(?:" + _ALLOWED_EN_SUBJECTS + r")\s+)?"
    r"(?:ok|pass(?:ed)?|safe|valid|satisfied|met|acceptable)"
    r"(?:\s+(?:100\s*%))?"
    r")\s*[.!]*\s*$",
    re.IGNORECASE,
)
_UNCONDITIONAL_SAFE_NEG_RE = re.compile(
    r"^\s*(?:"
    r"(?:(?:" + _ALLOWED_RU_SUBJECTS + r")\s+)?"
    r"(?:"
    r"не\s+(?:превыш\w*|наруш\w*|перегруж\w*)(?:\s+(?:норм\w*|допустим\w*|предел\w*|расчетн\w*|расчётн\w*))?(?:\s+(?:значени\w*|напряжени\w*|прогиб\w*|нагрузк\w*|норм\w*|предел\w*))?|"
    r"без\s+(?:перегруз\w*|наруш\w*|разруш\w*|отказ\w*|превышен\w*)|"
    r"(?:нет|отсутств\w*)\s+(?:перегруз\w*|наруш\w*|разруш\w*|отказ\w*|превышен\w*)|"
    r"(?:перегруз\w*|нарушени\w*|превышен\w*|отказ\w*)\s+(?:нет|отсутств\w*)"
    r")"
    r"|"
    r"(?:(?:" + _ALLOWED_EN_SUBJECTS + r")\s+)?"
    r"(?:"
    r"(?:does|do)\s+not\s+exceed(?:\s+(?:the\s+)?(?:limits?|allowable|norms?|threshold))?|"
    r"within\s+(?:the\s+)?(?:allowable\s+)?limits?|"
    r"no\s+(?:violation\w*|overload\w*|failure\w*|exceedance\w*)"
    r")"
    r")\s*[.!]*\s*$",
    re.IGNORECASE,
)
_HEDGING_UNCERTAINTY_RE = re.compile(
    r"(?<!\w)("
    r"вероятн\w*|возможн\w*|предположительн\w*|по-видимому|видимо|похоже|вроде|пожалуй|"
    r"скорее\s+всего|наверно\w*|может\s+быть|допустим|ориентировочн\w*|приблизительн\w*|"
    r"примерн\w*|почти|в\s+целом|в\s+основном|условн\w*|предварительн\w*|частичн\w*|"
    r"probably|possibly|likely|maybe|perhaps|presumably|apparently|apparently|"
    r"seems?|appears?|tentatively|roughly|mostly|generally|almost|nearly|"
    r"provisionally|conditionally|partially|uncertain\w*|assumed|assuming"
    r")(?!\w)",
    re.IGNORECASE,
)
_RESTRICTIVE_PREPOSITION_RE = re.compile(
    r"(?<!\w)(?:для|при|после|до|пока|если|кроме|но|однако|хотя|только|лишь|часть|части|из|без|for|with|without|when|if|after|before|until|except|but|only|some)(?!\w)",
    re.IGNORECASE,
)

# Safe double-negation phrases (e.g. "Нагрузка не превышает норму", "does not exceed limit")
# stripped before _FAIL_VERDICT_RE so "превышает" inside "не превышает" never false-FAILs.
_SAFE_NEGATED_FAIL_RE = re.compile(
    r"(?<!\w)("
    r"не\s+(?:превыш\w*|наруш\w*|разруш\w*|перегруж\w*|выход\w*\s+за\s+предел\w*)|"
    r"без\s+(?:перегруз\w*|наруш\w*|разруш\w*|отказ\w*|превышен\w*)|"
    r"(?:нет|отсутств\w*)\s+(?:перегруз\w*|наруш\w*|разруш\w*|отказ\w*|превышен\w*)|"
    r"(?:перегруз\w*|нарушени\w*|превышен\w*|отказ\w*)\s+(?:нет|отсутств\w*)|"
    r"(?:does|do)\s+not\s+exceed|not\s+exceeded|within\s+(?:the\s+)?limits?|"
    r"no\s+(?:violation\w*|overload\w*|failure\w*|exceedance\w*)"
    r")(?!\w)",
    re.IGNORECASE,
)

# Priority FAIL patterns (checked strictly before any PASS tokens; word-bounded so negations always win)
_FAIL_VERDICT_RE = re.compile(
    r"(?<!\w)("
    r"не\s+(?:(?:был[аои]?|будет|будут|может\s+быть|является|являются|вполне|полностью|совсем|до\s+конца)\s+)?"
    r"(?:обеспечен\w*|допустим\w*|год[ен]\w*|проход\w*|пройден\w*|выполнен\w*|удовлетвор\w*|соответств\w*|подтвержден\w*)|"
    r"недопустим\w*|негод[ен]\w*|неудовлетвор\w*|несоответств\w*|"
    r"недостаточн\w*|непрочн\w*|неустойчив\w*|непригод\w*|неработоспособ\w*|"
    r"не\s+хватает|"
    r"not\s+(?:(?:been|being)\s+)?(?:ok|pass\w*|satisf\w*|met|allow\w*|acceptable)|"
    r"unacceptable|inadequate|unsafe|exceeded|overload\w*|violat\w*|"
    r"fail(?:ed|ure)?|наруш\w*|перегруз\w*|превыш\w*|разруш\w*|аварийн\w*|запрещ[её]н\w*|брак\w*|"
    r"отказ\w*|ошибк\w*|error|invalid|rejected|false|ng"
    r")(?!\w)",
    re.IGNORECASE,
)

# Explicit PASS tokens (matched strictly at word boundaries, never inside negations or arbitrary words like "данные")
_EXACT_FAIL_WORDS = frozenset({"нет", "no"})
_EXACT_PASS_WORDS = frozenset({
    "ok",
    "pass",
    "passed",
    "да",
    "yes",
    "true",
    "годен",
    "годна",
    "годно",
    "проходит",
    "выполнено",
    "выполнена",
    "обеспечена",
    "обеспечено",
    "допустимо",
    "допустима",
    "safe",
    "valid",
})
_PASS_VERDICT_RE = re.compile(
    r"(?<!\w)("
    r"ok|pass(?:ed)?|safe|valid|"
    r"годен|годна|годно|"
    r"проходит|пройден[ао]?|"
    r"выполнен[оа]?|"
    r"обеспечен[ао]?|"
    r"допустим[оа]?|"
    r"удовлетворяет|соответствует"
    r")(?!\w)",
    re.IGNORECASE,
)
_ANY_NEGATION_WORD_RE = re.compile(r"(?<!\w)(?:не|нет|not|no|never|without)(?!\w)", re.IGNORECASE)


class DesignCheck(BaseModel):
    """A single normative engineering verification check extracted from a worksheet."""

    id: str
    label: str
    expression: str
    kind: Literal["inequality", "verdict", "utilization", "safety_factor"]
    status: Literal["PASS", "FAIL", "UNKNOWN", "ERROR"]
    value: Any = None
    display_value: str = ""
    unit: str = ""
    utilization_pct: float | None = None
    margin: float | None = None
    message: str = ""


class DesignChecksReport(BaseModel):
    """Structured summary table of all normative Design Checks in a calculation sheet."""

    title: str = ""
    total_checks: int = 0
    passed: int = 0
    failed: int = 0
    unknown: int = 0
    errors: int = 0
    ok: bool = True
    max_utilization_pct: float | None = None
    checks: list[DesignCheck] = Field(default_factory=list)


def _strip_combining_marks(s: str) -> str:
    return "".join(ch for ch in s if unicodedata.category(ch) not in ("Mn", "Mc"))


def _norm_check_ident(name: str) -> tuple[str, str]:
    canon = canonicalize_identifier(name).lower()
    base = _strip_combining_marks(canon)
    return canon, base


def _var_label(r: Region) -> str:
    if r.alias:
        return canonicalize_identifier(r.alias)
    canon_expr = canonicalize_expression_unicode(r.expression or "")
    m = _LHS_RE.match(canon_expr)
    if m:
        return canonicalize_identifier(m.group(1))
    return r.id


def _is_utilization_name(name: str) -> bool:
    for low in _norm_check_ident(name):
        if any(low == p or low.startswith(f"{p}_") or low.startswith(p) for p in _UTIL_PREFIXES):
            return True
    return False


def _is_explicit_safety_name(name: str) -> bool:
    for low in _norm_check_ident(name):
        if any(low == p or low.startswith(f"{p}_") or (p == "k_zap" and low.startswith("k_zap")) for p in _EXPLICIT_SAFETY_PREFIXES):
            return True
    return False


def _is_safety_name(name: str) -> bool:
    if _is_explicit_safety_name(name):
        return True
    for low in _norm_check_ident(name):
        if any(low == p or low.startswith(f"{p}_") for p in _EXACT_OR_UNDERSCORE_SAFETY):
            return True
        if any(low.startswith(p) for p in _CONTEXT_SAFETY_PREFIXES):
            return True
    return False


def _is_verdict_name(name: str) -> bool:
    for low in _norm_check_ident(name):
        if any(low == v or low.startswith(f"{v}_") or low.endswith(f"_{v}") for v in _VERDICT_NAMES):
            return True
    return False


def _classify_string_verdict(text: str) -> Literal["PASS", "FAIL"] | None:
    """Strictly classify explicit engineering verdict strings on a fail-closed principle.

    Positive PASS is granted ONLY for an unambiguous, unconditional affirmative statement.
    Any caveat, condition, exception, subset quantifier, non-100% percentage, question,
    multi-clause/compound phrasing, or unrecognized free-form sentence can NEVER yield PASS.
    """
    raw = text.strip()
    if not raw:
        return None
    # Serialized dicts/lists (e.g. FEM/control result payloads) are never textual design verdicts
    if raw[0] in ("{", "["):
        return None
    low = raw.lower()
    low_clean = low.strip(" .!?;:\"'()[]")
    if not low_clean:
        return None

    has_pass_word = bool(_PASS_VERDICT_RE.search(low)) or low_clean in _EXACT_PASS_WORDS

    # 1. Partial / caveat / conditional / subset / zero-margin disqualifiers
    #    (e.g. "выполнено частично", "кроме опоры", "при условии усиления", "для 2 из 3 узлов", "требует усиления")
    if _QUALIFIED_FAIL_RE.search(low):
        return "FAIL"
    for m_pct in _PARTIAL_PCT_RE.finditer(low):
        try:
            pct_val = float(m_pct.group(1).replace(",", "."))
        except ValueError:
            continue
        if pct_val < 100.0:
            return "FAIL" if (has_pass_word or _FAIL_VERDICT_RE.search(low)) else None

    # 2. Detect safe double-negations ("Нагрузка не превышает норму", "does not exceed limit")
    #    before running _FAIL_VERDICT_RE so "превышает" inside "не превышает" is not misread as FAIL.
    safe_neg_matched = bool(_SAFE_NEGATED_FAIL_RE.search(low))
    low_for_fail = _SAFE_NEGATED_FAIL_RE.sub(" ", low) if safe_neg_matched else low

    # 3. Priority FAIL detection (negated positive phrases, failure terms, exact "нет"/"no")
    if low_clean in _EXACT_FAIL_WORDS or _FAIL_VERDICT_RE.search(low_for_fail):
        return "FAIL"

    # Interrogative strings (e.g. "Прочность обеспечена?", "OK?") or hedging/modal words
    # (e.g. "Вероятно прочность обеспечена", "Probably safe") can NEVER yield PASS (fail-closed -> UNKNOWN).
    if "?" in raw or _HEDGING_UNCERTAINTY_RE.search(low):
        return None

    # Any compound punctuation or parenthetical note outside a strict single-clause verdict
    # cannot be unconditionally trusted as PASS (prevents compound/parenthetical caveats from slipping through).
    if any(sep in raw for sep in (",", ";", ":", "—", "–", "(", ")")):
        return None

    # 4. Safe negated-failure phrase ONLY when matching strict unconditional grammar without residual negations/qualifiers
    if (
        safe_neg_matched
        and not _ANY_NEGATION_WORD_RE.search(low_for_fail)
        and not _RESTRICTIVE_PREPOSITION_RE.search(low_for_fail)
        and _UNCONDITIONAL_SAFE_NEG_RE.match(raw)
    ):
        return "PASS"

    # 5. Exact single-word / exact-token PASS verdicts (e.g. "OK", "ГОДЕН", "Да")
    if low_clean in _EXACT_PASS_WORDS:
        return "PASS"

    # 6. Strict unconditional affirmative PASS whitelist (never arbitrary substring match!)
    if _ANY_NEGATION_WORD_RE.search(low_for_fail):
        return None
    if _RESTRICTIVE_PREPOSITION_RE.search(low_for_fail):
        return None
    if _UNCONDITIONAL_PASS_SENTENCE_RE.match(raw):
        return "PASS"
    return None


def _numeric_value(val: Any) -> float | None:
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)) and math.isfinite(float(val)):
        return float(val)
    return None


def _raw_result_value(res: Any) -> Any:
    """Return unrounded machine value (`raw_value`) for normative comparisons."""
    if getattr(res, "raw_value", None) is not None:
        return res.raw_value
    return res.value


def extract_design_checks(
    source: Worksheet | str | pathlib.Path,
    *,
    auto_evaluate: bool = True,
) -> DesignChecksReport:
    """Evaluate (if needed) and extract all normative Design Checks from an OpenMath worksheet."""
    ws = source if isinstance(source, Worksheet) else load_template(source)
    ws_eval = evaluate_worksheet(ws) if auto_evaluate else ws

    checks: list[DesignCheck] = []
    for r in ws_eval.sorted_regions():
        if r.kind != "math" or r.result is None:
            continue
        expr = (r.expression or "").strip()
        canon_expr = canonicalize_expression_unicode(expr)
        # Function definitions (e.g. piecewise `v_prof(t) := if_cond(...)`) are not normative checks
        if _FN_DEF_RE.match(canon_expr):
            continue
        label = _var_label(r)
        res = r.result
        raw_val = _raw_result_value(res)

        # Strip optional LHS 'var :=' when scanning for inequality operators
        rhs = expr.split(":=", 1)[1].strip() if ":=" in expr else expr
        rhs_clean = rhs.rstrip("=").strip()

        # 1. Explicit conditional verdict via if_cond(...) or explicit string verdict
        is_if_cond = "if_cond" in rhs_clean
        if is_if_cond and (not res.ok or isinstance(raw_val, str)):
            if not res.ok:
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="verdict",
                        status="ERROR",
                        value=None,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=f"Ошибка вычисления проверки '{label}': {res.error or 'evaluation error'}",
                    )
                )
                continue
            verdict_text = str(raw_val)
            verdict = _classify_string_verdict(verdict_text)
            checks.append(
                DesignCheck(
                    id=r.id,
                    label=label,
                    expression=expr,
                    kind="verdict",
                    status=verdict if verdict is not None else "UNKNOWN",
                    value=raw_val,
                    display_value=res.display_value,
                    unit=res.unit,
                    message=f"Условие '{label}': {verdict_text}",
                )
            )
            continue

        if res.ok and isinstance(raw_val, str):
            verdict_text = raw_val
            verdict = _classify_string_verdict(verdict_text)
            if verdict == "FAIL":
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="verdict",
                        status="FAIL",
                        value=raw_val,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=f"Отрицательное заключение '{label}': {verdict_text}",
                    )
                )
                continue
            if _is_verdict_name(label):
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="verdict",
                        status=verdict if verdict is not None else "UNKNOWN",
                        value=raw_val,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=(
                            f"Условие '{label}': {verdict_text}"
                            if verdict is not None
                            else f"Неопознанное текстовое заключение '{label}': {verdict_text}"
                        ),
                    )
                )
                continue

        # 2. Explicit inequality expression (e.g. `sigma <= R_y` or `ok_def := delta <= delta_lim`)
        if _INEQ_RE.search(rhs_clean) and not any(op in rhs_clean for op in ("==", "!=")):
            if not res.ok:
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="inequality",
                        status="ERROR",
                        value=None,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=f"Ошибка вычисления неравенства {rhs_clean}: {res.error or 'evaluation error'}",
                    )
                )
                continue
            num = _numeric_value(raw_val)
            if num is not None:
                passed = num > 0.5
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="inequality",
                        status="PASS" if passed else "FAIL",
                        value=raw_val,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=f"Неравенство {rhs_clean}: {'выполнено' if passed else 'нарушено'}",
                    )
                )
                continue

        # Skip explicit input parameters; for bare `operator == "define"` only skip ambiguous short prefixes
        # (like GOST load factors `K_H := 1.15`), while explicit `util*` / `k_safety*` / `fos*` are always checked.
        if r.alias_role == "input":
            continue

        is_util = _is_utilization_name(label)
        is_safety = _is_safety_name(label)
        if r.operator == "define" and not (is_util or _is_explicit_safety_name(label)):
            continue
        if not res.ok:
            if is_util or is_safety:
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="utilization" if is_util else "safety_factor",
                        status="ERROR",
                        value=None,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=f"Ошибка вычисления проверки '{label}': {res.error or 'evaluation error'}",
                    )
                )
            continue

        num = _numeric_value(raw_val)
        is_explicit_norm = is_util or _is_explicit_safety_name(label)
        if res.unit:
            if is_explicit_norm:
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="utilization" if is_util else "safety_factor",
                        status="ERROR",
                        value=raw_val,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=(
                            f"Недопустимая размерность '{res.unit}' для безразмерного нормативного "
                            f"коэффициента '{label}'"
                        ),
                    )
                )
            continue
        if num is None:
            if is_util or is_safety:
                checks.append(
                    DesignCheck(
                        id=r.id,
                        label=label,
                        expression=expr,
                        kind="utilization" if is_util else "safety_factor",
                        status="ERROR",
                        value=raw_val,
                        display_value=res.display_value,
                        unit=res.unit,
                        message=(
                            f"Недопустимое (комплексное, неконечное или нечисловое) значение для "
                            f"нормативного коэффициента '{label}': {res.display_value or raw_val}"
                        ),
                    )
                )
            continue

        # 3. Utilization ratio (`0.0 <= util_* <= 1.0`) — strict float64 comparison with zero overshoot tolerance
        if is_util:
            passed = 0.0 <= num <= 1.0
            util_pct = round(num * 100.0, 2)
            margin = round(1.0 - num, 6)
            if num < 0.0:
                msg_u = f"Недопустимое отрицательное значение коэффициента использования {label} = {util_pct:.1f}% (< 0%)"
            elif num > 1.0:
                msg_u = f"Коэффициент использования {label} = {util_pct:.1f}% (> 100%, значение {num:.16g})"
            else:
                msg_u = f"Коэффициент использования {label} = {util_pct:.1f}% (<= 100%)"
            checks.append(
                DesignCheck(
                    id=r.id,
                    label=label,
                    expression=expr,
                    kind="utilization",
                    status="PASS" if passed else "FAIL",
                    value=num,
                    display_value=res.display_value,
                    unit="",
                    utilization_pct=util_pct,
                    margin=margin,
                    message=msg_u,
                )
            )
            continue

        # 4. Safety factor (`k_safety >= 1.0`, `k_def >= 1.0`, `k_H >= 1.0`, etc.) — strict float64 comparison
        if is_safety:
            passed = num >= 1.0
            util_pct = round(100.0 / num, 2) if num > 1e-9 else None
            margin = round(num - 1.0, 6)
            checks.append(
                DesignCheck(
                    id=r.id,
                    label=label,
                    expression=expr,
                    kind="safety_factor",
                    status="PASS" if passed else "FAIL",
                    value=num,
                    display_value=res.display_value,
                    unit="",
                    utilization_pct=util_pct,
                    margin=margin,
                    message=f"Коэффициент запаса {label} = {num:.3g} ({'>= 1.0' if passed else f'< 1.0 (значение {num:.16g})'})",
                )
            )

    passed_cnt = sum(1 for c in checks if c.status == "PASS")
    failed_cnt = sum(1 for c in checks if c.status == "FAIL")
    unknown_cnt = sum(1 for c in checks if c.status == "UNKNOWN")
    error_cnt = sum(1 for c in checks if c.status == "ERROR")
    utils = [c.utilization_pct for c in checks if c.utilization_pct is not None]
    max_util = round(max(utils), 2) if utils else None

    return DesignChecksReport(
        title=ws_eval.title or "Расчетный лист",
        total_checks=len(checks),
        passed=passed_cnt,
        failed=failed_cnt,
        unknown=unknown_cnt,
        errors=error_cnt,
        ok=(failed_cnt == 0 and error_cnt == 0 and unknown_cnt == 0),
        max_utilization_pct=max_util,
        checks=checks,
    )


def format_design_checks_text(report: DesignChecksReport) -> str:
    """Format DesignChecksReport as a clean plain-text summary table for CLI output."""
    status_tag = "PASS" if report.ok else "FAIL"
    max_u = f" | Max utilization: {report.max_utilization_pct:.1f}%" if report.max_utilization_pct is not None else ""
    extra = ""
    if report.unknown:
        extra += f" | Unknown: {report.unknown}"
    if report.errors:
        extra += f" | Errors: {report.errors}"
    lines = [
        f"OpenMath Design Checks [{status_tag}] {report.title}",
        f"Total: {report.total_checks} | Passed: {report.passed} | Failed: {report.failed}{extra}{max_u}",
    ]
    if report.checks:
        lines.append("-" * 88)
        lines.append(f"{'Check':<18} {'Kind':<14} {'Status':<7} {'Util%':<8} {'Margin':<10} Expression")
        lines.append("-" * 88)
        for ch in report.checks:
            u_str = f"{ch.utilization_pct:.1f}%" if ch.utilization_pct is not None else "-"
            m_str = f"{ch.margin:+.3g}" if ch.margin is not None else "-"
            lines.append(f"{ch.label:<18} {ch.kind:<14} {ch.status:<7} {u_str:<8} {m_str:<10} {ch.expression}")
    return "\n".join(lines)
