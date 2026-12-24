import asyncio
import io
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pymupdf as fitz
from fastapi import HTTPException
from starlette.datastructures import UploadFile

from app import main
from app.api.hybrid import ask_hybrid
from app.schemas.hybrid import HybridAskRequest
from app.services import hybrid, storage
from app.services.rag import llm


class HybridTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parent / ".test-storage" / uuid4().hex
        self.root.mkdir(parents=True)
        self.originals, self.extracted, self.staging = [self.root / name for name in ("originals", "extracted", "staging")]
        for directory in (self.originals, self.extracted, self.staging): directory.mkdir()
        self.storage_patch = patch.multiple(storage, ORIGINALS_DIR=self.originals, EXTRACTED_DIR=self.extracted, STAGING_DIR=self.staging)
        self.storage_patch.start()
        self.csv_id = self.upload("actuals.csv", b"Year,Revenue USD\n2025,120\n2025,30\n")
        self.eur_id = self.upload("eur.csv", b"Year,Revenue EUR\n2025,150\n")
        self.pdf_id = self.upload_pdf()
        self.chunk = {"chunk_id": "c1", "document_id": self.pdf_id, "filename": "plan.pdf", "page_number": 2, "text": "Northstar revenue target: $100 USD in 2025.", "similarity": 0.91}

    def tearDown(self):
        self.storage_patch.stop()
        for directory in (self.originals, self.extracted, self.staging, self.root):
            for child in directory.iterdir():
                if child.is_file(): child.unlink()
        for directory in (self.originals, self.extracted, self.staging, self.root): directory.rmdir()

    def upload(self, name, data):
        result = asyncio.run(main.upload_documents([UploadFile(filename=name, file=io.BytesIO(data))]))
        self.assertTrue(result["results"][0]["success"], result)
        return result["documents"][0]["id"]

    def upload_pdf(self):
        document = fitz.open(); page = document.new_page(); page.insert_text((72, 72), "Northstar revenue target: $100 USD in 2025.")
        data = document.tobytes(); document.close()
        return self.upload("plan.pdf", data)

    def test_csv_only_calculation_and_source_identity(self):
        result = hybrid.ask("What is the total revenue?", [self.csv_id])
        self.assertEqual(result["classification"], "tabular")
        self.assertIn("SUM(Revenue USD) = 150", result["answer"])
        reference = result["calculations"][0]["source_references"][0]
        self.assertEqual(reference["document_id"], self.csv_id)
        self.assertEqual(reference["row_number"], 2)
        self.assertEqual(reference["document_type"], "csv")

    def test_excel_only_calculation(self):
        from openpyxl import Workbook
        book = Workbook(); sheet = book.active; sheet.title = "Actuals"; sheet.append(["Revenue", "Year"]); sheet.append([45, 2025])
        data = io.BytesIO(); book.save(data)
        xlsx_id = self.upload("actuals.xlsx", data.getvalue())
        result = hybrid.ask("What is the total revenue?", [xlsx_id])
        self.assertEqual(result["classification"], "tabular")
        self.assertEqual(result["calculations"][0]["result"], 45)
        self.assertEqual(result["calculations"][0]["source_references"][0]["cells"]["A2"], "Revenue")
        with patch.object(hybrid.vector_store, "search", return_value=[self.chunk]):
            combined = hybrid.ask("Compare the 2025 revenue target with actual", [self.pdf_id, xlsx_id])
        self.assertEqual(combined["classification"], "both")
        self.assertEqual(combined["tabular_evidence"][0]["document_type"], "xlsx")
        self.assertEqual(combined["tabular_evidence"][0]["source_references"][0]["cells"]["A2"], "Revenue")

    def test_pdf_only_retrieves_only_selected_document_and_formats_citation(self):
        with patch.object(hybrid.vector_store, "search", return_value=[self.chunk]) as search, patch.object(llm, "answer_question", return_value=("The target was $100 [plan.pdf, page 2].", [])):
            result = hybrid.ask("What was the revenue target?", [self.pdf_id])
        self.assertEqual(result["classification"], "pdf")
        self.assertIn("plan.pdf, page 2", result["answer"])
        search.assert_called_once()
        self.assertEqual(search.call_args.args[3], {self.pdf_id})

    def test_cross_source_target_achievement_is_deterministic(self):
        with patch.object(hybrid.vector_store, "search", return_value=[self.chunk]):
            result = hybrid.ask("Did the 2025 revenue target get achieved in actuals?", [self.pdf_id, self.csv_id])
        self.assertEqual(result["classification"], "both")
        self.assertIn("Difference (actual − reported) = 150 − 100 = 50 USD", result["answer"])
        self.assertIn("target was achieved or exceeded", result["answer"])
        self.assertEqual(result["pdf_evidence"][0]["page_number"], 2)
        self.assertEqual(result["tabular_evidence"][0]["document_id"], self.csv_id)

    def test_incompatible_units_and_reporting_period_are_reported(self):
        with patch.object(hybrid.vector_store, "search", return_value=[self.chunk]):
            incompatible = hybrid.ask("Compare 2025 revenue target with actual", [self.pdf_id, self.eur_id])
            old_period_chunk = {**self.chunk, "text": "Revenue target: $100 USD in 2024."}
        with patch.object(hybrid.vector_store, "search", return_value=[old_period_chunk]):
            period = hybrid.ask("Compare the 2025 revenue target with actual", [self.pdf_id, self.csv_id])
        self.assertTrue(any("uses USD" in item for item in incompatible["limitations"]))
        self.assertTrue(any("matching requested reporting period" in item for item in period["limitations"]))

    def test_ambiguous_question_returns_clarification_and_missing_evidence_is_explicit(self):
        ambiguous = hybrid.ask("Tell me about revenue", [self.pdf_id, self.csv_id])
        self.assertEqual(ambiguous["classification"], "clarification")
        self.assertIn("Please specify", ambiguous["answer"])
        with patch.object(hybrid.vector_store, "search", return_value=[]):
            missing = hybrid.ask("What is the reported revenue?", [self.pdf_id])
        self.assertEqual(missing["answer"], llm.INSUFFICIENT_EVIDENCE)

    def test_api_validation_and_provider_failure(self):
        with self.assertRaises(Exception):
            HybridAskRequest(question="x", document_ids=[self.csv_id])
        with self.assertRaises(HTTPException) as missing:
            ask_hybrid(HybridAskRequest(question="total revenue", document_ids=["0" * 32]))
        self.assertEqual(missing.exception.status_code, 404)
        with patch.object(hybrid.vector_store, "search", return_value=[self.chunk]), patch.object(llm, "answer_question", side_effect=llm.LLMProviderError("provider unavailable")):
            with self.assertRaises(HTTPException) as failure:
                ask_hybrid(HybridAskRequest(question="What was the target?", document_ids=[self.pdf_id]))
        self.assertEqual(failure.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
