import os
import re
from typing import Any

from app.services import storage
from app.services.rag import llm, vector_store
from app.services.rag.embeddings import EmbeddingError
from app.services.rag.vector_store import VectorStoreError
from app.services import tabular
from app.services.tabular import TabularQueryError, query_document


_COMPARISON_TERMS = re.compile(r"\b(compare|versus|vs\.?|difference|target|actual|achieved|shortfall|over(?:\s+or\s+under)?)\b", re.I)
_CALC_TERMS = re.compile(r"\b(total|sum|average|mean|count|number of|minimum|maximum|highest|lowest|compare|percentage|share|calculate|how much|actual|target)\b", re.I)
_TEXT_TERMS = re.compile(r"\b(report|reported|disclosed|describe|explain|risk|policy|strategy|narrative|what does .* say)\b", re.I)


class HybridServiceError(ValueError):
    pass


def _classify(question: str, records: list[dict[str, Any]]) -> str:
    has_pdf = any(record["metadata"]["file_type"] == "pdf" for record in records)
    has_table = any(record["metadata"]["file_type"] in {"xlsx", "csv"} for record in records)
    if has_pdf and has_table and _COMPARISON_TERMS.search(question):
        return "both"
    if has_pdf and has_table and _TEXT_TERMS.search(question) and not _CALC_TERMS.search(question):
        return "pdf"
    if has_table and (not has_pdf or _CALC_TERMS.search(question)):
        return "tabular"
    if has_pdf and not has_table:
        return "pdf"
    if has_pdf and has_table:
        return "clarification"
    raise HybridServiceError("Selected documents do not include supported PDF, XLSX, or CSV files.")


def _evidence(chunk: dict[str, Any]) -> dict[str, Any]:
    return {
        "document_id": chunk["document_id"], "filename": chunk["filename"], "document_type": "pdf",
        "page_number": chunk["page_number"], "text": chunk["text"], "chunk_id": chunk["chunk_id"],
        "similarity": chunk["similarity"],
    }


def _calculation(response: dict[str, Any], file_type: str) -> dict[str, Any]:
    document_id = response["document_id"]
    refs = [{
        "document_id": document_id,
        "filename": ref["document_name"],
        "document_type": file_type,
        "worksheet": ref.get("worksheet"),
        "row_number": ref.get("row_number"),
        "column_names": ref.get("column_names", []),
        "cells": ref.get("cells", {}),
    } for ref in response["source_references"]]
    return {
        "document_id": document_id, "document_name": response["document_name"], "document_type": file_type,
        "worksheet": response.get("worksheet"), "operation": response["operation"], "formula": response["formula"],
        "result": response["result"], "explanation": response["explanation"], "source_references": refs,
    }


def _calculation_question(record: dict[str, Any], question: str) -> str:
    try:
        dataset = tabular._select_dataset(record, None, question)
        columns = [str(column) for column in dataset["columns"]]
        types = {item["name"]: item["semantic_type"] for item in tabular._column_schemas(dataset)}
        metric = tabular._resolve_column(question, columns, types)
        grouped = tabular._group_column(question, columns, types)
    except TabularQueryError:
        raise
    if metric is None:
        raise TabularQueryError("Name a numerical column for the comparison.")
    lower = question.casefold()
    operation = next((word for word in ("average", "count", "minimum", "maximum", "total") if word in lower), "total")
    year = next(iter(re.findall(r"\b(?:19|20)\d{2}\b", question)), None)
    return " ".join(part for part in (operation, metric, f"by {grouped}" if grouped else None, f"in {year}" if year else None) if part)


def _reported_target(question: str, evidence: list[dict[str, Any]]) -> tuple[float, str, int | None] | None:
    pattern = re.compile(r"\b(?:target|reported(?:\s+\w+){0,2}|forecast|revenue|sales|expense|profit)\b.{0,36}?([$€£]?\s*\d[\d,]*(?:\.\d+)?\s*(?:million|billion|thousand|[kmb])?)", re.I)
    requested_year = next(iter(re.findall(r"\b(?:19|20)\d{2}\b", question)), None)
    for item in evidence:
        for match in pattern.finditer(item["text"]):
            excerpt = item["text"]
            if requested_year and requested_year not in excerpt:
                continue
            amount_text = match.group(1).replace(",", "").strip()
            amount_match = re.match(r"([$€£]?)\s*(\d+(?:\.\d+)?)\s*(million|billion|thousand|[kmb])?", amount_text, re.I)
            if not amount_match:
                continue
            amount = float(amount_match.group(2))
            suffix = (amount_match.group(3) or "").casefold()
            amount *= {"k": 1_000, "thousand": 1_000, "m": 1_000_000, "million": 1_000_000, "b": 1_000_000_000, "billion": 1_000_000_000}.get(suffix, 1)
            symbol = amount_match.group(1)
            unit = {"$": "USD", "€": "EUR", "£": "GBP"}.get(symbol, "")
            year_match = re.search(r"\b(?:19|20)\d{2}\b", excerpt)
            return amount, unit, int(year_match.group()) if year_match else None
    return None


def _table_scalar(calculation: dict[str, Any]) -> float | None:
    result = calculation["result"]
    if isinstance(result, (int, float)):
        return float(result)
    return None


def _comparison(question: str, pdf_evidence: list[dict[str, Any]], calculations: list[dict[str, Any]]) -> tuple[str | None, list[str]]:
    limitations = []
    if not _COMPARISON_TERMS.search(question) or not pdf_evidence or not calculations:
        return None, limitations
    target = _reported_target(question, pdf_evidence)
    if target is None:
        limitations.append("No reported target value with a matching requested reporting period was found in the retrieved PDF evidence.")
        return None, limitations
    actual_calc = next((item for item in calculations if _table_scalar(item) is not None), None)
    if actual_calc is None:
        limitations.append("The selected spreadsheet calculation did not produce a single numeric actual value for comparison.")
        return None, limitations
    numeric_calculations = [item for item in calculations if _table_scalar(item) is not None]
    if len(numeric_calculations) > 1:
        limitations.append("Multiple selected spreadsheets produced numeric actuals; select one dataset so the target comparison has a single defined actual value.")
        return None, limitations
    target_value, pdf_unit, target_year = target
    table_unit = next((unit for name in actual_calc["formula"].split() for unit in ("USD", "EUR", "GBP", "%") if unit.casefold() in name.casefold()), "")
    if pdf_unit and table_unit and pdf_unit != table_unit:
        limitations.append(f"The reported target uses {pdf_unit}, while the spreadsheet column indicates {table_unit}; the values cannot be compared directly.")
        return None, limitations
    if not pdf_unit or not table_unit:
        limitations.append("The source units are not explicit and compatible in both documents, so no target-versus-actual arithmetic was performed.")
        return None, limitations
    requested_year = next(iter(re.findall(r"\b(?:19|20)\d{2}\b", question)), None)
    if requested_year and target_year != int(requested_year):
        limitations.append("The retrieved PDF target does not identify the same reporting period requested for the spreadsheet calculation.")
        return None, limitations
    actual = _table_scalar(actual_calc)
    difference = actual - target_value
    outcome = "achieved or exceeded" if difference >= 0 else "not achieved"
    conclusion = f"The target was {outcome}." if re.search(r"\btarget\b", question, re.I) else ("The spreadsheet actual is above the reported value." if difference > 0 else "The spreadsheet actual is below the reported value." if difference < 0 else "The spreadsheet actual matches the reported value.")
    return f"The reported value was {target_value:g} {pdf_unit}; the spreadsheet actual was {actual:g} {table_unit}. Difference (actual − reported) = {actual:g} − {target_value:g} = {difference:g} {table_unit}. {conclusion}", limitations


def ask(question: str, document_ids: list[str], conversation_context: str | None = None) -> dict[str, Any]:
    records = []
    for document_id in document_ids:
        if not re.fullmatch(r"[a-f0-9]{32}", document_id):
            raise FileNotFoundError("Document not found.")
        record = storage.get_document(document_id)
        if record is None:
            raise FileNotFoundError("Document not found.")
        records.append(record)
    effective_question = f"{conversation_context.strip()}\n{question}" if conversation_context and conversation_context.strip() else question
    classification = _classify(effective_question, records)
    if classification == "clarification":
        return {"question": question, "classification": classification, "answer": "This could be a PDF question or a spreadsheet calculation. Please specify which source or whether you want both compared.", "pdf_evidence": [], "tabular_evidence": [], "calculations": [], "limitations": ["The selected documents include both PDFs and spreadsheets, but the question does not make the intended source clear."]}

    selected_pdfs = {record["metadata"]["id"] for record in records if record["metadata"]["file_type"] == "pdf"}
    selected_tables = [record for record in records if record["metadata"]["file_type"] in {"xlsx", "csv"}]
    pdf_chunks: list[dict[str, Any]] = []
    limitations: list[str] = []
    if classification in {"pdf", "both"} and selected_pdfs:
        try:
            top_k = max(1, min(20, int(os.getenv("RAG_TOP_K", "4"))))
            threshold = float(os.getenv("RAG_MIN_SIMILARITY", "0.20"))
            if not -1 <= threshold <= 1:
                raise ValueError("invalid threshold")
            pdf_chunks = vector_store.search(effective_question, top_k, threshold, selected_pdfs)
        except (EmbeddingError, VectorStoreError, ValueError) as exc:
            raise RuntimeError("Semantic retrieval is temporarily unavailable.") from exc

    calculations = []
    if classification in {"tabular", "both"}:
        for record in selected_tables:
            try:
                table_question = _calculation_question(record, effective_question) if classification == "both" else effective_question
                result = query_document(record["metadata"]["id"], table_question)
                calculations.append(_calculation(result, record["metadata"]["file_type"]))
            except TabularQueryError as exc:
                limitations.append(f"{record['metadata']['name']}: {exc}")
    pdf_evidence = [_evidence(chunk) for chunk in pdf_chunks]
    if classification == "pdf":
        if not pdf_evidence:
            answer = llm.INSUFFICIENT_EVIDENCE
            limitations.append("No relevant indexed PDF evidence was retrieved from the selected documents.")
        else:
            try:
                answer, _ = llm.answer_question(effective_question, pdf_chunks)
            except llm.LLMProviderError as exc:
                raise RuntimeError(str(exc)) from exc
    elif classification == "tabular":
        answer = "\n".join(f"Calculated {item['formula']} = {item['result']} from {item['document_name']}" for item in calculations) or llm.INSUFFICIENT_EVIDENCE
        if not calculations:
            limitations.append("No selected spreadsheet produced a supported calculation for this question.")
    else:
        combined, comparison_limitations = _comparison(question, pdf_evidence, calculations)
        limitations.extend(comparison_limitations)
        pieces = []
        if pdf_evidence:
            pieces.append("Reported PDF evidence: " + " ".join(f"\"{item['text'][:450]}\" ({item['filename']}, page {item['page_number']})" for item in pdf_evidence))
        else:
            limitations.append("No relevant indexed PDF evidence was retrieved from the selected documents.")
        if calculations:
            pieces.append("Spreadsheet calculations: " + "; ".join(f"{item['formula']} = {item['result']} ({item['document_name']}{', ' + item['worksheet'] if item['worksheet'] else ''})" for item in calculations))
        else:
            limitations.append("No selected spreadsheet produced a supported calculation for this question.")
        if combined:
            pieces.append(combined)
        answer = "\n".join(pieces) if pieces else llm.INSUFFICIENT_EVIDENCE
    if conversation_context:
        limitations.append("Conversation context was used to interpret the follow-up; it was not treated as evidence.")
    return {
        "question": question, "classification": classification, "answer": answer,
        "pdf_evidence": pdf_evidence, "tabular_evidence": calculations, "calculations": calculations,
        "limitations": list(dict.fromkeys(limitations)),
    }
