import re
from decimal import Decimal, InvalidOperation
from typing import Any

from app.schemas.verification import EvidenceRecord, VerificationCheckRequest


_STOP = {"a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "in", "is", "it", "of", "on", "or", "the", "to", "was", "were", "with", "this", "that", "reported", "calculated", "according", "usd", "eur", "gbp", "cad", "aud", "jpy", "percent", "percentage", "million", "billion", "thousand"}
_NUMBER = re.compile(r"(?<![A-Za-z])([$€£]?\s*-?\d[\d,]*(?:\.\d+)?\s*(?:%|million|billion|thousand|[kmb])?)(?![A-Za-z])", re.I)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_OPINION = re.compile(r"\b(i think|i believe|in my opinion|should|recommend|it seems|may be|might be|could be|suggests that)\b", re.I)
_CLAUSE = re.compile(r"\s+and\s+(?=(?:the\s+)?[A-Za-z][A-Za-z0-9 _-]{0,32}?\s+(?:was|were|is|are|increased|decreased|reached|totaled|reported|calculated|achieved|fell|rose)\b)", re.I)
_UNIT_ALIASES = {"$": "USD", "€": "EUR", "£": "GBP", "dollar": "USD", "dollars": "USD", "euro": "EUR", "euros": "EUR", "pound": "GBP", "pounds": "GBP", "percent": "%", "%": "%"}
_COMPARISON = re.compile(r"\b(compare[ds]?|difference|versus|vs\.?|higher|lower|above|below|exceeded|shortfall|achieved|increased|decreased|more than|less than)\b", re.I)
_GENERIC_NAMES = {"revenue", "profit", "expense", "expenses", "sales", "target", "actual", "reported", "the", "this", "it"}


def _claims(answer: str) -> list[str]:
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+|\n+", answer) if part.strip()]
    result = []
    for sentence in sentences:
        for clause in _CLAUSE.split(sentence):
            clause = clause.strip(" \t,;")
            if clause:
                result.append(clause)
    return result


def _claim_categories(claim: str) -> list[str]:
    content = re.sub(r"\[[^\]]+\]", "", claim)
    years = {Decimal(year) for year in _YEAR.findall(content)}
    categories = []
    if any(number not in years for number in _numbers(content)):
        categories.append("numerical")
    if years or re.search(r"\b(date|month|quarter|year|period|annual|monthly)\b", content, re.I):
        categories.append("date")
    named = [word for word in re.findall(r"\b[A-Z][a-z]{2,}\b", content) if word.casefold() not in _GENERIC_NAMES]
    if named:
        categories.append("name")
    if _COMPARISON.search(content):
        categories.append("comparison")
    if not categories:
        categories.append("descriptive")
    return categories


def _tokens(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-zA-Z][a-zA-Z0-9_-]*", text.casefold()) if word not in _STOP and not _YEAR.fullmatch(word)}


def _parse_number(raw: str) -> Decimal | None:
    value = raw.strip().replace(",", "")
    multiplier = Decimal(1)
    suffix = re.search(r"(million|billion|thousand|[kmb])\s*$", value, re.I)
    if suffix:
        multiplier = {"k": Decimal(1000), "thousand": Decimal(1000), "m": Decimal(1_000_000), "million": Decimal(1_000_000), "b": Decimal(1_000_000_000), "billion": Decimal(1_000_000_000)}[suffix.group(1).casefold()]
        value = value[:suffix.start()].strip()
    value = re.sub(r"^[$€£]\s*|%$", "", value).strip()
    try:
        return Decimal(value) * multiplier
    except InvalidOperation:
        return None


def _numbers(text: str) -> list[Decimal]:
    values = []
    for match in _NUMBER.finditer(text):
        parsed = _parse_number(match.group(1))
        if parsed is not None:
            values.append(parsed)
    return values


def _unit(text: str, explicit: str | None = None) -> str | None:
    if explicit:
        lowered = explicit.strip().casefold()
        return _UNIT_ALIASES.get(lowered, explicit.strip().upper())
    for symbol, canonical in (("$", "USD"), ("€", "EUR"), ("£", "GBP")):
        if symbol in text:
            return canonical
    match = re.search(r"\b(USD|EUR|GBP|CAD|AUD|JPY)\b", text, re.I)
    if match:
        return match.group(1).upper()
    if "%" in text or re.search(r"\bpercent(?:age)?\b", text, re.I):
        return "%"
    return None


def _period(text: str, explicit: str | None = None) -> str | None:
    if explicit:
        return explicit.strip()
    match = _YEAR.search(text)
    return match.group() if match else None


def _calculate(operation: str, operands: list[Decimal]) -> Decimal:
    if operation == "sum":
        return sum(operands, Decimal(0))
    if operation == "average":
        return sum(operands, Decimal(0)) / Decimal(len(operands))
    if operation == "count":
        return Decimal(len(operands))
    if operation == "min":
        return min(operands)
    if operation == "max":
        return max(operands)
    if operation == "difference":
        if len(operands) != 2:
            raise ValueError("difference needs exactly two operands")
        return operands[0] - operands[1]
    if operation == "percentage":
        if len(operands) != 2 or operands[1] == 0:
            raise ValueError("percentage needs two operands and a non-zero denominator")
        return operands[0] / operands[1] * Decimal(100)
    raise ValueError("unsupported operation")


def _calculation_issue(item: EvidenceRecord) -> str | None:
    if item.calculation is None:
        return None
    try:
        expected = _calculate(item.calculation.operation, item.calculation.operands)
    except (ValueError, ZeroDivisionError) as exc:
        return f"Attached {item.calculation.operation} calculation is invalid: {exc}."
    tolerance = max(Decimal("1e-8"), abs(expected) * Decimal("1e-8"))
    if abs(expected - item.calculation.result) > tolerance:
        return f"Attached {item.calculation.operation} result {item.calculation.result} does not match the recomputed value {expected}."
    if item.value is not None and abs(item.value - item.calculation.result) > tolerance:
        return "Evidence numeric value does not match its calculation result."
    return None


def _record_numbers(item: EvidenceRecord) -> list[Decimal]:
    if item.calculation:
        return [item.calculation.result]
    if item.value is not None:
        return [item.value]
    return _numbers(item.text or "")


def _record_text(item: EvidenceRecord) -> str:
    sections = [item.text or "", item.metric or "", item.period or "", item.unit or "", ", ".join(item.column_names)]
    if item.calculation:
        sections += [item.calculation.operation, str(item.calculation.result), item.calculation.unit or "", item.calculation.period or ""]
    return " ".join(sections)


def _relevance(claim: str, item: EvidenceRecord) -> bool:
    claim_tokens = _tokens(claim)
    source_tokens = _tokens(_record_text(item))
    metric_tokens = _tokens(item.metric or "")
    if metric_tokens and metric_tokens.issubset(claim_tokens):
        return True
    overlap = claim_tokens & source_tokens
    return bool(overlap) and len(overlap) / max(1, min(len(claim_tokens), len(source_tokens))) >= 0.2


def _citation(item: EvidenceRecord) -> str:
    if item.document_type == "pdf":
        return f"[{item.filename}, page {item.page_number}]"
    if item.document_type == "xlsx":
        refs = ", ".join(item.cells.keys()) or ", ".join(str(ref.get("cells", "")) for ref in item.source_references if ref.get("cells"))
        suffix = f", cells {refs}" if refs else ""
        return f"[{item.filename}, worksheet {item.worksheet}{suffix}]"
    if item.document_type == "csv":
        rows = [str(item.row_number)] if item.row_number is not None else [str(ref.get("row_number")) for ref in item.source_references if ref.get("row_number") is not None]
        row_text = ", ".join(dict.fromkeys(rows))
        columns = ", ".join(item.column_names)
        return f"[{item.filename}, row {row_text}{', columns ' + columns if columns else ''}]"
    references = []
    for ref in item.source_references:
        filename = str(ref.get("filename") or item.filename)
        if ref.get("worksheet"):
            cells = ref.get("cells") or {}
            coordinates = ", ".join(cells.keys()) if isinstance(cells, dict) else str(cells)
            references.append(f"{filename}, worksheet {ref['worksheet']}{', cells ' + coordinates if coordinates else ''}")
        elif ref.get("row_number") is not None:
            columns = ref.get("column_names") or []
            references.append(f"{filename}, row {ref['row_number']}{', columns ' + ', '.join(columns) if columns else ''}")
    if references:
        return "[" + "; ".join(dict.fromkeys(references)) + "]"
    return f"[{item.filename}, calculated evidence]"


def _citation_present(claim: str, supporting: list[EvidenceRecord]) -> bool:
    citations = re.findall(r"\[([^\]]+)\]", claim)
    if not citations:
        return False
    for item in supporting:
        for citation in citations:
            lowered = citation.casefold()
            if item.filename.casefold() not in lowered:
                continue
            if item.document_type == "pdf" and f"page {item.page_number}" in lowered:
                return True
            if item.document_type == "xlsx" and item.worksheet and f"worksheet {item.worksheet}" in lowered:
                if not item.cells or any(coordinate.casefold() in lowered for coordinate in item.cells):
                    return True
            if item.document_type == "csv" and item.row_number is not None and re.search(rf"\brow\s+{item.row_number}\b", lowered):
                return True
            if item.document_type == "calculation":
                for ref in item.source_references:
                    if ref.get("filename", item.filename).casefold() not in lowered:
                        continue
                    if ref.get("worksheet") and f"worksheet {ref['worksheet']}" in lowered:
                        return True
                    if ref.get("row_number") is not None and re.search(rf"\brow\s+{ref['row_number']}\b", lowered):
                        return True
                if not item.source_references and "calculated evidence" in lowered:
                    return True
    return False


def _metric(item: EvidenceRecord, claim: str) -> str:
    if item.metric:
        return " ".join(_tokens(item.metric))
    tokens = _tokens(claim) & _tokens(item.text or "")
    return " ".join(sorted(tokens))


def _same_metric_period(left: EvidenceRecord, right: EvidenceRecord, claim: str) -> bool:
    left_metric = _metric(left, claim)
    right_metric = _metric(right, claim)
    if not left_metric or not right_metric or left_metric != right_metric:
        return False
    left_period = _period(_record_text(left), left.period or (left.calculation.period if left.calculation else None))
    right_period = _period(_record_text(right), right.period or (right.calculation.period if right.calculation else None))
    return left_period is not None and left_period == right_period


def _locator(item: EvidenceRecord) -> str:
    return _citation(item)


def _verify_claim(claim: str, evidence: list[EvidenceRecord]) -> dict[str, Any]:
    if _OPINION.search(claim):
        return {"claim_text": claim, "claim_type": "opinion", "claim_categories": _claim_categories(claim), "status": "INSUFFICIENT_EVIDENCE", "citation_present": False, "supporting_evidence": [], "contradicting_evidence": [], "explanation": "This is phrased as an opinion or recommendation, so it was not evaluated as a verifiable factual claim."}
    claim_content = re.sub(r"\[[^\]]+\]", "", claim)
    candidates = [item for item in evidence if _relevance(claim_content, item)]
    claim_years = {Decimal(year) for year in _YEAR.findall(claim_content)}
    claim_numbers = [number for number in _numbers(claim_content) if number not in claim_years]
    claim_unit = _unit(claim_content)
    claim_period = _period(claim_content)
    matched = []
    contradicted = []
    arithmetic_issues = []
    period_mismatch = False
    unit_mismatch = False
    unrecomputed_calculation = False
    partial_numeric = False
    aligned_periods = set()
    if claim_numbers and claim_period is None:
        for item in candidates:
            if _calculation_issue(item):
                continue
            values = _record_numbers(item)
            values_match = all(any(abs(expected - actual) <= max(Decimal("1e-8"), abs(expected) * Decimal("1e-8")) for actual in values) for expected in claim_numbers)
            source_unit = _unit(_record_text(item), item.unit or (item.calculation.unit if item.calculation else None))
            if values_match and (not claim_unit or not source_unit or claim_unit == source_unit):
                source_period = _period(_record_text(item), item.period or (item.calculation.period if item.calculation else None))
                if source_period:
                    aligned_periods.add(source_period)
    for item in candidates:
        issue = _calculation_issue(item)
        if issue:
            arithmetic_issues.append(issue)
            continue
        source_period = _period(_record_text(item), item.period or (item.calculation.period if item.calculation else None))
        if claim_period and source_period != claim_period:
            period_mismatch = True
            continue
        if not claim_period and source_period and aligned_periods and source_period not in aligned_periods:
            period_mismatch = True
            continue
        source_unit = _unit(_record_text(item), item.unit or (item.calculation.unit if item.calculation else None))
        if claim_unit and source_unit is None:
            unit_mismatch = True
            continue
        if claim_unit and source_unit and claim_unit != source_unit:
            unit_mismatch = True
            contradicted.append(item)
            continue
        values = _record_numbers(item)
        if item.document_type == "calculation" and item.calculation is None and claim_numbers:
            unrecomputed_calculation = True
        numeric_match = not claim_numbers or any(any(abs(expected - actual) <= max(Decimal("1e-8"), abs(expected) * Decimal("1e-8")) for actual in values) for expected in claim_numbers)
        if numeric_match:
            matched.append(item)
        elif claim_numbers and values:
            contradicted.append(item)

    if claim_numbers and matched:
        matched_values = [value for item in matched for value in _record_numbers(item)]
        partial_numeric = not all(any(abs(expected - actual) <= max(Decimal("1e-8"), abs(expected) * Decimal("1e-8")) for actual in matched_values) for expected in claim_numbers)

    for index, left in enumerate(candidates):
        for right in candidates[index + 1:]:
            if not _same_metric_period(left, right, claim):
                continue
            left_values, right_values = _record_numbers(left), _record_numbers(right)
            left_unit = _unit(_record_text(left), left.unit or (left.calculation.unit if left.calculation else None))
            right_unit = _unit(_record_text(right), right.unit or (right.calculation.unit if right.calculation else None))
            if left_values and right_values and left_unit == right_unit and left_values[0] != right_values[0]:
                if left not in contradicted: contradicted.append(left)
                if right not in contradicted: contradicted.append(right)

    if len(contradicted) >= 2:
        status = "CONFLICTING_EVIDENCE"
        explanation = "Relevant sources give different values for the same identified metric and reporting period. Neither source was selected as authoritative."
    elif contradicted and matched:
        status = "CONFLICTING_EVIDENCE"
        explanation = "Some evidence supports the claim while other relevant evidence gives a different value. The conflict is unresolved."
    elif contradicted:
        status = "CONFLICTING_EVIDENCE"
        explanation = "Relevant evidence contradicts the claim's value or unit."
    elif matched:
        citation_present = _citation_present(claim, matched)
        status = "SUPPORTED" if citation_present else "PARTIALLY_SUPPORTED"
        explanation = "The claim matches the supplied evidence." if citation_present else "The claim matches supplied evidence, but the original answer does not contain a verifiable citation for it."
        if partial_numeric:
            status = "PARTIALLY_SUPPORTED"
            explanation = "Evidence supports only some of the numerical values in this claim; the full numerical statement was not verified."
        if unrecomputed_calculation:
            status = "PARTIALLY_SUPPORTED"
            explanation += " The supplied calculation result matched, but its operands were not provided for independent arithmetic recomputation."
        if period_mismatch:
            status = "PARTIALLY_SUPPORTED"
            explanation += " Other evidence is from a different reporting period and was not used for this match."
    else:
        status = "INSUFFICIENT_EVIDENCE"
        details = []
        if period_mismatch: details.append("available evidence is for a different reporting period")
        if unit_mismatch: details.append("available evidence uses a different unit")
        if arithmetic_issues: details.extend(arithmetic_issues)
        explanation = "No supplied evidence supports this claim" + (": " + "; ".join(details) if details else ".")
    return {
        "claim_text": claim, "claim_type": "factual", "claim_categories": _claim_categories(claim), "status": status,
        "citation_present": _citation_present(claim, matched),
        "supporting_evidence": matched, "contradicting_evidence": contradicted,
        "explanation": explanation,
    }


def check(request: VerificationCheckRequest) -> dict[str, Any]:
    claims = [_verify_claim(claim, request.evidence) for claim in _claims(request.generated_answer)]
    if not claims:
        claims = [{"claim_text": request.generated_answer, "claim_type": "factual", "claim_categories": _claim_categories(request.generated_answer), "status": "INSUFFICIENT_EVIDENCE", "citation_present": False, "supporting_evidence": [], "contradicting_evidence": [], "explanation": "No factual claim could be extracted from the answer."}]
    statuses = [claim["status"] for claim in claims if claim["claim_type"] == "factual"]
    if "CONFLICTING_EVIDENCE" in statuses:
        overall = "CONFLICTING_EVIDENCE"
    elif statuses and all(status == "SUPPORTED" for status in statuses):
        overall = "SUPPORTED"
    elif "SUPPORTED" in statuses or "PARTIALLY_SUPPORTED" in statuses:
        overall = "PARTIALLY_SUPPORTED"
    else:
        overall = "INSUFFICIENT_EVIDENCE"
    contradiction_notes = []
    for result in claims:
        if result["status"] != "CONFLICTING_EVIDENCE":
            continue
        refs = "; ".join(f"{item.filename} {_locator(item)}" for item in result["contradicting_evidence"])
        contradiction_notes.append(f"{result['claim_text']}: conflicting source values at {refs}.")
    corrected = []
    for result in claims:
        if result["claim_type"] != "factual":
            continue
        if result["status"] in {"SUPPORTED", "PARTIALLY_SUPPORTED"} and result["supporting_evidence"] and "only some of the numerical values" not in result["explanation"]:
            citation = " ".join(dict.fromkeys(_citation(item) for item in result["supporting_evidence"]))
            claim_text = result["claim_text"].rstrip(".")
            if not result["citation_present"]:
                claim_text = f"{claim_text} {citation}"
            if "operands were not provided" in result["explanation"]:
                claim_text += " (calculated result not independently recomputed)"
            corrected.append(f"{claim_text}." if not result["citation_present"] or "operands were not provided" in result["explanation"] else result["claim_text"].strip())
        elif result["status"] == "CONFLICTING_EVIDENCE":
            refs = "; ".join(_locator(item) for item in result["contradicting_evidence"])
            corrected.append(f"Sources conflict on this claim; no value is treated as authoritative ({refs}).")
    if not corrected:
        corrected_answer = "Insufficient evidence in the supplied documents to verify the factual claims in this answer."
    else:
        corrected_answer = " ".join(corrected)
    explanation = {
        "SUPPORTED": "All factual claims matched supplied evidence and had valid citations.",
        "PARTIALLY_SUPPORTED": "Some claims lack evidence or citations; the corrected answer contains only supported claims.",
        "CONFLICTING_EVIDENCE": "At least one claim has conflicting source evidence; the response preserves the conflict without choosing an authority.",
        "INSUFFICIENT_EVIDENCE": "The supplied evidence does not support the factual claims in the answer.",
    }[overall]
    return {"overall_status": overall, "original_answer": request.generated_answer, "claims": claims, "contradictions": contradiction_notes, "suggested_corrected_answer": corrected_answer, "explanation": explanation}
