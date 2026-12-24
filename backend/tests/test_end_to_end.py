import io
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pymupdf as fitz
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.main import app
from app.services import storage
from app.services.rag import llm, vector_store


def make_pdf() -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Northstar 2025 revenue target: $200 USD.")
    data = document.tobytes()
    document.close()
    return data


def make_xlsx() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Actuals"
    sheet.append(["Year", "Revenue USD"])
    sheet.append([2024, 80])
    sheet.append([2025, 90])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


class ApplicationWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parent / ".test-storage" / uuid4().hex
        self.root.mkdir(parents=True)
        self.originals, self.extracted, self.staging = [self.root / name for name in ("originals", "extracted", "staging")]
        for directory in (self.originals, self.extracted, self.staging):
            directory.mkdir()
        self.storage_patch = patch.multiple(storage, ORIGINALS_DIR=self.originals, EXTRACTED_DIR=self.extracted, STAGING_DIR=self.staging)
        self.storage_patch.start()
        self.vector_status_patch = patch.object(vector_store, "get_status", return_value="Pending")
        self.vector_status_patch.start()
        self.delete_index_patch = patch.object(vector_store, "delete_index", return_value=True)
        self.delete_index_patch.start()
        self.client = TestClient(app)

    def tearDown(self):
        self.delete_index_patch.stop()
        self.vector_status_patch.stop()
        self.storage_patch.stop()
        for directory in (self.originals, self.extracted, self.staging, self.root):
            for child in directory.iterdir():
                if child.is_file():
                    child.unlink()
        for directory in (self.originals, self.extracted, self.staging, self.root):
            directory.rmdir()

    def test_upload_to_rag_tabular_hybrid_verification_and_deletion(self):
        csv_data = b"Year,Revenue USD\n2024,80\n2025,110\n2025,140\n"
        uploaded = self.client.post("/api/documents/upload", files=[
            ("files", ("report.pdf", make_pdf(), "application/pdf")),
            ("files", ("actuals.xlsx", make_xlsx(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("actuals.csv", csv_data, "text/csv")),
        ])
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        result = uploaded.json()
        self.assertEqual(len(result["documents"]), 3)
        self.assertTrue(all(item["success"] for item in result["results"]))
        by_type = {item["file_type"]: item for item in result["documents"]}
        pdf_id, xlsx_id, csv_id = (by_type[file_type]["id"] for file_type in ("pdf", "xlsx", "csv"))

        listing = self.client.get("/api/documents")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["count"], 3)
        pdf_detail = self.client.get(f"/api/documents/{pdf_id}").json()
        self.assertIn("2025 revenue target", pdf_detail["extracted_content"]["pages"][0]["text"])
        self.assertEqual(self.client.get(f"/api/documents/{xlsx_id}").json()["extracted_content"]["worksheets"][0]["name"], "Actuals")
        self.assertEqual(self.client.get(f"/api/documents/{csv_id}").json()["extracted_content"]["rows"][0]["row_number"], 2)

        with patch.object(vector_store, "set_status"), patch.object(vector_store, "index_document", return_value={"status": "Indexed", "chunk_count": 1, "reused": False}):
            indexed = self.client.post(f"/api/rag/index/{pdf_id}")
        self.assertEqual(indexed.status_code, 200, indexed.text)
        self.assertEqual(indexed.json()["status"], "Indexed")

        chunk = {"chunk_id": "e2e-pdf-1", "document_id": pdf_id, "filename": "report.pdf", "page_number": 1, "text": "Northstar 2025 revenue target: $200 USD.", "similarity": 0.94}
        rag_answer = "Northstar's 2025 revenue target was $200 USD [report.pdf, page 1]."
        with patch.object(vector_store, "search", return_value=[chunk]), patch.object(llm, "answer_question", return_value=(rag_answer, [chunk])):
            searched = self.client.post("/api/rag/search", json={"question": "What is Northstar's 2025 revenue target?"})
            answered = self.client.post("/api/rag/ask", json={"question": "What is Northstar's 2025 revenue target?"})
        self.assertEqual(searched.status_code, 200)
        self.assertEqual(searched.json()["matches"][0]["page_number"], 1)
        self.assertIn("report.pdf, page 1", answered.json()["answer"])

        table_schema = self.client.get(f"/api/tabular/schema/{csv_id}")
        self.assertEqual(table_schema.status_code, 200)
        table_answer = self.client.post("/api/tabular/query", json={"document_id": csv_id, "question": "What is the total revenue in 2025?"})
        self.assertEqual(table_answer.status_code, 200, table_answer.text)
        self.assertEqual(table_answer.json()["result"], 250)
        excel_answer = self.client.post("/api/tabular/query", json={"document_id": xlsx_id, "question": "What is the total revenue in 2025?", "worksheet": "Actuals"})
        self.assertEqual(excel_answer.json()["result"], 90)
        self.assertIn("B3", excel_answer.json()["source_references"][0]["cells"])

        with patch.object(vector_store, "search", return_value=[chunk]):
            hybrid_answer = self.client.post("/api/hybrid/ask", json={"question": "Compare the 2025 revenue target with actual", "document_ids": [pdf_id, csv_id]})
        self.assertEqual(hybrid_answer.status_code, 200, hybrid_answer.text)
        hybrid_body = hybrid_answer.json()
        self.assertEqual(hybrid_body["classification"], "both")
        self.assertIn("actual − reported", hybrid_body["answer"])
        self.assertEqual(hybrid_body["pdf_evidence"][0]["page_number"], 1)
        self.assertEqual(hybrid_body["tabular_evidence"][0]["source_references"][0]["row_number"], 3)

        verification_evidence = [
            {**hybrid_body["pdf_evidence"][0], "metric": "Revenue", "period": "2025", "unit": "USD"},
            {
                "document_id": csv_id, "filename": "actuals.csv", "document_type": "calculation",
                "metric": "Revenue", "text": "Revenue actual calculated as 250 USD in 2025.", "period": "2025", "unit": "USD", "value": 250,
                "source_references": hybrid_body["tabular_evidence"][0]["source_references"],
            },
        ]
        verified = self.client.post("/api/verification/check", json={
            "question": "Compare the 2025 revenue target with actual",
            "generated_answer": hybrid_body["answer"],
            "evidence": verification_evidence,
            "document_ids": [pdf_id, csv_id],
        })
        self.assertEqual(verified.status_code, 200, verified.text)
        self.assertIn(verified.json()["overall_status"], {"SUPPORTED", "PARTIALLY_SUPPORTED", "CONFLICTING_EVIDENCE", "INSUFFICIENT_EVIDENCE"})
        self.assertEqual(verified.json()["original_answer"], hybrid_body["answer"])

        for document_id in (pdf_id, xlsx_id, csv_id):
            deleted = self.client.delete(f"/api/documents/{document_id}")
            self.assertEqual(deleted.status_code, 200, deleted.text)
            self.assertEqual(self.client.get(f"/api/documents/{document_id}").status_code, 404)
        self.assertEqual(self.client.get("/api/documents").json()["count"], 0)

    def test_invalid_upload_and_missing_ids_fail_gracefully(self):
        unsupported = self.client.post("/api/documents/upload", files=[("files", ("script.txt", b"not supported", "text/plain"))])
        self.assertEqual(unsupported.status_code, 200)
        self.assertFalse(unsupported.json()["results"][0]["success"])
        missing_table = self.client.post("/api/tabular/query", json={"document_id": "0" * 32, "question": "total revenue"})
        self.assertEqual(missing_table.status_code, 404)
        invalid_verification = self.client.post("/api/verification/check", json={"question": "x", "generated_answer": ""})
        self.assertEqual(invalid_verification.status_code, 422)


if __name__ == "__main__":
    unittest.main()
