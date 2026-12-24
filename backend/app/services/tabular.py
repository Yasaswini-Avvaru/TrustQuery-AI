import re
from typing import Any

import pandas as pd

from app.services import storage


class TabularQueryError(ValueError):
    pass


NUMERIC = "numerical"
CATEGORICAL = "categorical"
TEXTUAL = "textual"
DATE = "date"
MAX_REFERENCES = 200


def _normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _semantic_type(name: str, series: pd.Series) -> str:
    if re.search(r"\b(date|datetime|year|month|quarter|period|time)\b", name.casefold()):
        return DATE
    if pd.api.types.is_numeric_dtype(series):
        return NUMERIC
    values = series.dropna()
    if len(values):
        parsed = pd.to_datetime(values, errors="coerce", format="mixed")
        if float(parsed.notna().mean()) >= 0.85:
            return DATE
    distinct = int(values.nunique(dropna=True)) if len(values) else 0
    if distinct <= max(20, int(max(1, len(values)) * 0.3)):
        return CATEGORICAL
    return TEXTUAL


def _datasets(record: dict[str, Any]) -> list[dict[str, Any]]:
    file_type = record["metadata"].get("file_type")
    content = record.get("content", {})
    if file_type == "csv":
        return [{"worksheet": None, "columns": content.get("columns", []), "rows": content.get("rows", [])}]
    if file_type == "xlsx":
        return [
            {"worksheet": sheet.get("name"), "columns": sheet.get("columns", []), "rows": sheet.get("rows", [])}
            for sheet in content.get("worksheets", [])
        ]
    raise TabularQueryError("Tabular analysis supports uploaded XLSX and CSV documents only.")


def _frame(dataset: dict[str, Any]) -> pd.DataFrame:
    columns = dataset["columns"]
    rows = dataset["rows"]
    values = [row.get("values", []) for row in rows]
    padded = [list(row[:len(columns)]) + [None] * max(0, len(columns) - len(row)) for row in values]
    frame = pd.DataFrame(padded, columns=columns)
    frame["__source_row"] = [row.get("row_number") for row in rows]
    frame["__source_cells"] = [row.get("cells", {}) for row in rows]
    return frame


def _column_schemas(dataset: dict[str, Any]) -> list[dict[str, Any]]:
    frame = _frame(dataset)
    schemas = []
    for column in dataset["columns"]:
        series = frame[column]
        schemas.append({
            "name": str(column),
            "data_type": str(series.dtype),
            "semantic_type": _semantic_type(str(column), series),
            "missing_values": int(series.isna().sum()),
            "distinct_values": int(series.nunique(dropna=True)),
        })
    return schemas


def _duplicate_count(dataset: dict[str, Any]) -> int:
    frame = _frame(dataset)
    if not dataset["columns"] or frame.empty:
        return 0
    return int(frame[dataset["columns"]].duplicated().sum())


def analyze_document(document_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9]{32}", document_id):
        raise FileNotFoundError("Document not found.")
    record = storage.get_document(document_id)
    if record is None:
        raise FileNotFoundError("Document not found.")
    datasets = _datasets(record)
    if not datasets:
        raise TabularQueryError("The document contains no worksheets or rows to analyze.")
    return {
        "document_id": document_id,
        "document_name": record["metadata"]["name"],
        "file_type": record["metadata"]["file_type"],
        "datasets": [
            {
                "worksheet": dataset["worksheet"],
                "columns": _column_schemas(dataset),
                "row_count": len(dataset["rows"]),
                "duplicate_rows": _duplicate_count(dataset),
            }
            for dataset in datasets
        ],
        "assumptions": ["Duplicate rows are reported but retained in calculations.", "Missing values are excluded from numeric aggregations."],
    }


def _select_dataset(record: dict[str, Any], requested_sheet: str | None, question: str) -> dict[str, Any]:
    datasets = _datasets(record)
    if record["metadata"]["file_type"] == "csv":
        return datasets[0]
    if requested_sheet:
        matches = [item for item in datasets if str(item["worksheet"]).casefold() == requested_sheet.casefold()]
        if not matches:
            available = ", ".join(str(item["worksheet"]) for item in datasets)
            raise TabularQueryError(f"Worksheet '{requested_sheet}' was not found. Available worksheets: {available}.")
        return matches[0]
    mentioned = [item for item in datasets if _normalized(str(item["worksheet"])) in _normalized(question)]
    if len(mentioned) == 1:
        return mentioned[0]
    if len(datasets) == 1:
        return datasets[0]
    raise TabularQueryError("Select a worksheet before querying this workbook.")


_ALIASES = {
    "revenue": {"revenue", "sales", "income"},
    "sales": {"sales", "revenue", "income"},
    "expense": {"expense", "expenses", "expenditure", "cost", "costs"},
    "expenses": {"expenses", "expense", "expenditure", "cost", "costs"},
    "expenditure": {"expenditure", "expense", "expenses", "cost", "costs"},
    "cost": {"cost", "costs", "expense", "expenses", "expenditure"},
    "region": {"region", "area", "territory"},
    "area": {"area", "region", "territory"},
    "territory": {"territory", "region", "area"},
}


def _resolve_column(question: str, columns: list[str], semantic_types: dict[str, str] | None = None) -> str | None:
    normalized_question = f" {_normalized(question)} "
    explicit = []
    for column in columns:
        normalized_column = _normalized(str(column))
        alternatives = {normalized_column, *normalized_column.split()}
        if normalized_column.endswith("s"):
            alternatives.add(normalized_column[:-1])
        else:
            alternatives.add(f"{normalized_column}s")
        for alias, names in _ALIASES.items():
            if normalized_column in names:
                alternatives.add(alias)
        if any(f" {alternative} " in normalized_question for alternative in alternatives if alternative):
            explicit.append((len(normalized_column), str(column)))
    if not explicit:
        return None
    explicit.sort(reverse=True)
    best_length = explicit[0][0]
    best = [column for length, column in explicit if length == best_length]
    if len(best) > 1:
        raise TabularQueryError(f"The question matches multiple columns: {', '.join(best)}. Name one column explicitly.")
    selected = best[0]
    if semantic_types is not None and semantic_types.get(selected) != NUMERIC:
        raise TabularQueryError(f"Column '{selected}' is not numerical and cannot be used for this calculation.")
    return selected


def _group_column(question: str, columns: list[str], semantic_types: dict[str, str]) -> str | None:
    match = re.search(r"\b(?:by|across|per|for each|which)\s+([a-zA-Z][a-zA-Z0-9 _-]{0,48}?)(?=\s+(?:has|have|with|and|using|where|in|for)\b|[?.!,]|$)", question, re.IGNORECASE)
    phrase = match.group(1).strip() if match else ""
    if not phrase:
        match = re.search(r"\bwhich\s+([a-zA-Z][a-zA-Z0-9 _-]{0,32}?)\s+has\s+(?:the\s+)?(?:highest|lowest|maximum|minimum)", question, re.IGNORECASE)
        phrase = match.group(1).strip() if match else ""
    if not phrase:
        return None
    selected = _resolve_column(phrase, columns)
    if selected and semantic_types.get(selected) in {CATEGORICAL, DATE}:
        return selected
    return None


def _apply_filters(question: str, frame: pd.DataFrame, columns: list[str], types: dict[str, str]) -> tuple[pd.DataFrame, list[str], list[str]]:
    filtered = frame.copy()
    descriptions = []
    used_columns = []
    year_matches = re.findall(r"\b(?:19|20)\d{2}\b", question)
    if year_matches:
        year = int(year_matches[0])
        date_columns = [column for column in columns if types[column] == DATE]
        year_column = next((column for column in date_columns if re.search(r"\byear\b", column, re.IGNORECASE)), None)
        if year_column:
            numeric_years = pd.to_numeric(filtered[year_column], errors="coerce")
            date_years = pd.to_datetime(filtered[year_column], errors="coerce", format="mixed").dt.year
            mask = numeric_years.eq(year) | date_years.eq(year)
            filtered = filtered[mask]
            descriptions.append(f"{year_column} = {year}")
            used_columns.append(year_column)
        else:
            date_column = next((column for column in date_columns if types[column] == DATE), None)
            if date_column:
                years = pd.to_datetime(filtered[date_column], errors="coerce", format="mixed").dt.year
                filtered = filtered[years.eq(year)]
                descriptions.append(f"year({date_column}) = {year}")
                used_columns.append(date_column)

    explicit = re.search(r"\b(?:where|with)\s+([a-zA-Z][a-zA-Z0-9 _-]{0,48}?)\s+(?:is|equals?|=)\s+([^,.?]+)", question, re.IGNORECASE)
    if explicit and re.match(r"\s*(?:greater|more|above|over|less|below|under|at least|at most)\b", explicit.group(2), re.IGNORECASE):
        explicit = None
    if explicit:
        column = _resolve_column(explicit.group(1), columns)
        if column is None:
            raise TabularQueryError(f"Could not identify filter column '{explicit.group(1).strip()}'.")
        value = explicit.group(2).strip().strip("'\"")
        series = filtered[column]
        numeric_value = pd.to_numeric(pd.Series([value]), errors="coerce").iloc[0]
        if pd.api.types.is_numeric_dtype(series) and pd.notna(numeric_value):
            mask = pd.to_numeric(series, errors="coerce").eq(numeric_value)
        else:
            mask = series.astype("string").str.casefold().eq(value.casefold())
        filtered = filtered[mask.fillna(False)]
        descriptions.append(f"{column} = {value}")
        used_columns.append(column)
    else:
        category_filter = re.search(r"\b(?:in|for|within)\s+(?:the\s+)?([a-zA-Z][a-zA-Z -]{0,32}?)(?:\s+(?:region|area|territory))?(?=[?.!,]|$)", question, re.IGNORECASE)
        if category_filter and not re.fullmatch(r"(?:19|20)\d{2}", category_filter.group(1).strip()):
            value = category_filter.group(1).strip()
            category_columns = [column for column in columns if types[column] == CATEGORICAL and re.search(r"\b(region|area|territory)\b", column, re.IGNORECASE)]
            if len(category_columns) == 1:
                column = category_columns[0]
                filtered = filtered[filtered[column].astype("string").str.casefold().eq(value.casefold()).fillna(False)]
                descriptions.append(f"{column} = {value}")
                used_columns.append(column)

    comparison = re.search(r"\b([a-zA-Z][a-zA-Z0-9 _-]{0,40}?)\s+(?:is\s+)?(greater than|more than|above|over|less than|below|under|at least|at most)\s+(-?\d+(?:\.\d+)?)", question, re.IGNORECASE)
    if comparison:
        column = _resolve_column(comparison.group(1), columns, types)
        if column is None:
            raise TabularQueryError(f"Could not identify numeric filter column '{comparison.group(1).strip()}'.")
        operator = comparison.group(2).casefold()
        value = float(comparison.group(3))
        series = pd.to_numeric(filtered[column], errors="coerce")
        if operator in {"greater than", "more than", "above", "over"}:
            mask = series > value
            symbol = ">"
        elif operator == "at least":
            mask = series >= value
            symbol = ">="
        elif operator == "at most":
            mask = series <= value
            symbol = "<="
        else:
            mask = series < value
            symbol = "<"
        filtered = filtered[mask]
        descriptions.append(f"{column} {symbol} {value:g}")
        used_columns.append(column)
    return filtered, descriptions, list(dict.fromkeys(used_columns))


def _references(frame: pd.DataFrame, dataset_columns: list[str], referenced_columns: list[str], document_name: str, worksheet: str | None) -> tuple[list[dict[str, Any]], bool]:
    references = []
    seen = set()
    for _, row in frame.iterrows():
        source_row = row.get("__source_row")
        key = (worksheet, source_row)
        if key in seen:
            continue
        seen.add(key)
        cells = row.get("__source_cells", {}) or {}
        selected_cells = {}
        if worksheet:
            for coordinate, value in cells.items():
                match = re.match(r"([A-Z]+)", str(coordinate).upper())
                if match and value is not None:
                    index = 0
                    for character in match.group(1):
                        index = index * 26 + ord(character) - ord("A") + 1
                    index -= 1
                    if 0 <= index < len(dataset_columns) and dataset_columns[index] in referenced_columns:
                        selected_cells[str(coordinate)] = dataset_columns[index]
        references.append({
            "document_name": document_name,
            "worksheet": worksheet,
            "row_number": int(source_row) if pd.notna(source_row) else None,
            "column_names": referenced_columns,
            "cells": selected_cells if worksheet else {},
        })
        if len(references) >= MAX_REFERENCES:
            break
    return references, len(seen) > MAX_REFERENCES


def _native(value: Any) -> Any:
    if pd.isna(value):
        return None
    if hasattr(value, "item"):
        value = value.item()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def query_document(document_id: str, question: str, worksheet: str | None = None) -> dict[str, Any]:
    if not re.fullmatch(r"[a-f0-9]{32}", document_id):
        raise FileNotFoundError("Document not found.")
    record = storage.get_document(document_id)
    if record is None:
        raise FileNotFoundError("Document not found.")
    dataset = _select_dataset(record, worksheet, question)
    columns = [str(column) for column in dataset["columns"]]
    if not columns:
        raise TabularQueryError("The selected dataset has no columns.")
    frame = _frame(dataset)
    if frame.empty:
        raise TabularQueryError("The selected dataset contains no rows.")
    schemas = _column_schemas(dataset)
    types = {item["name"]: item["semantic_type"] for item in schemas}
    filtered, filters, filter_columns = _apply_filters(question, frame, columns, types)
    if filtered.empty:
        raise TabularQueryError("No rows match the requested filters.")

    metric = _resolve_column(question, columns, types)
    lower = question.casefold()
    grouped = _group_column(question, columns, types)
    if grouped == metric:
        grouped = None
    if any(word in lower for word in ("percentage", "percent", "share")) and grouped:
        operation = "percentage_by_group"
    elif grouped and any(word in lower for word in ("highest", "maximum", "largest", "top", "lowest", "minimum", "smallest")):
        operation = "group_by_extreme"
    elif grouped:
        operation = "group_by_average" if any(word in lower for word in ("average", "mean")) else "group_by_sum"
    elif any(word in lower for word in ("count", "how many", "number of")):
        operation = "count"
    elif any(word in lower for word in ("average", "mean")):
        operation = "average"
    elif any(word in lower for word in ("minimum", "lowest", "smallest")):
        operation = "min"
    elif any(word in lower for word in ("maximum", "highest", "largest")):
        operation = "max"
    elif any(word in lower for word in ("total", "sum", "add up")):
        operation = "sum"
    else:
        raise TabularQueryError("I could not map that question to a supported calculation. Try total, average, count, minimum, maximum, or group results by a column.")

    if operation == "count" and metric is None:
        used_columns = list(dict.fromkeys(filter_columns + columns))
        result: Any = int(len(filtered))
        formula = "COUNT(rows after filters)"
        explanation = f"Counted {len(filtered)} data rows after applying the requested filters."
        source_frame = filtered
    elif operation == "count":
        used_columns = list(dict.fromkeys(filter_columns + [metric]))
        result = int(filtered[metric].count())
        formula = f"COUNT({metric})"
        explanation = f"Counted non-missing values in {metric} after applying the requested filters."
        source_frame = filtered[filtered[metric].notna()]
    elif metric is None:
        raise TabularQueryError("Name a numerical column to calculate. The question did not identify one unambiguously.")
    elif types[metric] != NUMERIC:
        raise TabularQueryError(f"Column '{metric}' is not numerical and cannot be aggregated.")
    elif operation in {"sum", "average", "min", "max"}:
        values = pd.to_numeric(filtered[metric], errors="coerce")
        numeric = values.dropna()
        if numeric.empty:
            raise TabularQueryError(f"Column '{metric}' has no numeric values after filtering.")
        if operation == "sum":
            raw_result = numeric.sum()
            formula = f"SUM({metric})"
        elif operation == "average":
            raw_result = numeric.mean()
            formula = f"AVERAGE({metric})"
        elif operation == "min":
            raw_result = numeric.min()
            formula = f"MIN({metric})"
        else:
            raw_result = numeric.max()
            formula = f"MAX({metric})"
        result = _native(raw_result)
        used_columns = list(dict.fromkeys(filter_columns + [metric]))
        source_frame = filtered[values.eq(raw_result)] if operation in {"min", "max"} else filtered[values.notna()]
        explanation = f"Applied {formula} to {len(numeric)} non-missing values in {metric}."
    elif operation in {"group_by_sum", "group_by_average", "group_by_extreme", "percentage_by_group"}:
        values = pd.to_numeric(filtered[metric], errors="coerce")
        valid = filtered[values.notna()].copy()
        valid["__metric_value"] = values[values.notna()]
        if valid.empty:
            raise TabularQueryError(f"Column '{metric}' has no numeric values after filtering.")
        grouped_values = valid.groupby(grouped, dropna=False)["__metric_value"]
        aggregate = grouped_values.mean() if operation == "group_by_average" else grouped_values.sum()
        if operation == "percentage_by_group":
            denominator = float(aggregate.sum())
            if denominator == 0:
                raise TabularQueryError("Cannot calculate percentage shares because the total is zero.")
            aggregate = aggregate / denominator * 100
            formula = f"SUM({metric}) by {grouped} / SUM({metric}) * 100"
        elif operation == "group_by_average":
            formula = f"AVERAGE({metric}) GROUP BY {grouped}"
        else:
            formula = f"SUM({metric}) GROUP BY {grouped}"
        result_rows = [{"group": _native(key), "value": _native(value)} for key, value in aggregate.items()]
        if operation == "group_by_extreme":
            highest = not any(word in lower for word in ("lowest", "minimum", "smallest"))
            result_rows.sort(key=lambda item: (item["value"] is None, item["value"]), reverse=highest)
            result = result_rows[0]
        else:
            result_rows.sort(key=lambda item: str(item["group"]).casefold())
            result = result_rows
        used_columns = list(dict.fromkeys(filter_columns + [grouped, metric]))
        source_frame = valid
        explanation = f"Grouped {metric} by {grouped}; missing {metric} values were excluded."
    else:
        raise TabularQueryError("Unsupported tabular operation.")

    references, truncated = _references(source_frame, columns, used_columns, record["metadata"]["name"], dataset["worksheet"])
    assumptions = ["Duplicate rows are retained; they may represent separate transactions.", "Missing values are excluded from numeric calculations."]
    if filters:
        assumptions.append("Applied filters: " + "; ".join(filters) + ".")
    if truncated:
        assumptions.append(f"Source references are limited to the first {MAX_REFERENCES} rows.")
    worksheet_name = dataset["worksheet"]
    return {
        "document_id": document_id,
        "document_name": record["metadata"]["name"],
        "worksheet": worksheet_name,
        "question": question,
        "operation": operation,
        "formula": formula,
        "result": result,
        "explanation": explanation,
        "source_references": references,
        "assumptions": assumptions,
    }
