import asyncio
import io
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pymupdf as fitz
from openpyxl import Workbook
from fastapi import HTTPException
from starlette.datastructures import UploadFile

from app import main
from app.services import storage


def pdf_bytes(text: str = "Known PDF revenue: 120.") -> bytes:
    document = fitz.open()
    page = document.new_page()
    if text:
        page.insert_text((72, 72), text)
    result = document.tobytes()
    document.close()
    return result


def xlsx_bytes() -> bytes:
    workbook = Workbook()
    first = workbook.active
    first.title = "Income"
    first.append(["Year", "Revenue"])
    first.append([2025, 120.5])
    second = workbook.create_sheet("Costs")
    second.append(["Category", "Amount"])
    second.append(["Operations", 45])
    output = io.BytesIO()
    workbook.save(output)
    return output.getvalue()


def upload(filename: str, content: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(content))


class DocumentApiTests(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(__file__).resolve().parent / ".test-storage" / uuid4().hex
        root.mkdir(parents=True)
        self.root = root
        self.originals = root / "originals"
        self.extracted = root / "extracted"
        self.staging = root / "staging"
        for directory in (self.originals, self.extracted, self.staging):
            directory.mkdir()
        self.storage_patch = patch.multiple(
            storage,
            ORIGINALS_DIR=self.originals,
            EXTRACTED_DIR=self.extracted,
            STAGING_DIR=self.staging,
        )
        self.storage_patch.start()

    def tearDown(self) -> None:
        self.storage_patch.stop()
        for directory in (self.originals, self.extracted, self.staging, self.root):
            for child in directory.iterdir():
                if child.is_file():
                    child.unlink()
        for directory in (self.originals, self.extracted, self.staging, self.root):
            directory.rmdir()

    def call_upload(self, *files: UploadFile) -> dict:
        return asyncio.run(main.upload_documents(list(files)))

    def test_valid_pdf_preserves_page_text_and_metadata(self) -> None:
        result = self.call_upload(upload("report.pdf", pdf_bytes()))
        document = result["documents"][0]
        detail = main.get_document(document["id"])
        self.assertEqual(document["status"], "completed")
        self.assertEqual(detail["extracted_content"]["page_count"], 1)
        self.assertIn("Known PDF revenue: 120.", detail["extracted_content"]["pages"][0]["text"])
        self.assertEqual(detail["extracted_content"]["pages"][0]["page_number"], 1)

    def test_valid_excel_extracts_multiple_sheets_and_cell_values(self) -> None:
        result = self.call_upload(upload("statements.xlsx", xlsx_bytes()))
        content = main.get_document(result["documents"][0]["id"])["extracted_content"]
        self.assertEqual(content["worksheet_count"], 2)
        self.assertEqual(content["worksheets"][0]["columns"], ["Year", "Revenue"])
        self.assertEqual(content["worksheets"][0]["rows"][0]["cells"]["B2"], 120.5)
        self.assertEqual(content["worksheets"][1]["name"], "Costs")

    def test_valid_csv_infers_numeric_values_and_row_references(self) -> None:
        result = self.call_upload(upload("income.csv", b"Year,Revenue\n2025,120.5\n2026,140\n"))
        content = main.get_document(result["documents"][0]["id"])["extracted_content"]
        self.assertEqual(content["columns"], ["Year", "Revenue"])
        self.assertEqual(content["rows"][0]["row_number"], 2)
        self.assertEqual(content["rows"][0]["values"], [2025, 120.5])
        self.assertIn("Revenue", content["data_types"])

    def test_unsupported_type_is_reported_without_saving(self) -> None:
        result = self.call_upload(upload("notes.txt", b"plain text"))
        self.assertFalse(result["results"][0]["success"])
        self.assertEqual(storage.list_documents(), [])

    def test_file_size_limit_is_enforced(self) -> None:
        with patch.object(main, "MAX_UPLOAD_SIZE", 4):
            result = self.call_upload(upload("large.csv", b"A,B\n1,2\n"))
        self.assertFalse(result["results"][0]["success"])
        self.assertIn("upload limit", result["results"][0]["error"])

    def test_empty_and_corrupted_documents_are_rejected(self) -> None:
        result = self.call_upload(
            upload("empty.csv", b""),
            upload("broken.pdf", b"%PDF-this is not a PDF"),
            upload("empty-page.pdf", pdf_bytes("")),
        )
        self.assertEqual(len(result["documents"]), 0)
        self.assertEqual(len(result["results"]), 3)
        self.assertTrue(all(not item["success"] for item in result["results"]))

    def test_malformed_csv_is_reported_gracefully(self) -> None:
        result = self.call_upload(upload("bad.csv", b"A,B\n1,2\n3,4,5\n"))
        self.assertFalse(result["results"][0]["success"])

    def test_multiple_files_and_duplicate_names_get_unique_ids(self) -> None:
        result = self.call_upload(
            upload("same.csv", b"A,B\n1,2\n"),
            upload("same.csv", b"A,B\n3,4\n"),
        )
        ids = [document["id"] for document in result["documents"]]
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual([document["name"] for document in storage.list_documents()], ["same.csv", "same.csv"])
        self.assertEqual(len(list(self.originals.iterdir())), 2)

    def test_list_status_missing_document_and_delete_clean_both_stores(self) -> None:
        result = self.call_upload(upload("delete.csv", b"Name,Amount\nA,9\n"))
        document_id = result["documents"][0]["id"]
        self.assertEqual(main.get_documents()["count"], 1)
        self.assertEqual(main.get_document_status(document_id)["status"], "completed")
        self.assertTrue(main.remove_document(document_id)["deleted"])
        self.assertEqual(len(list(self.originals.iterdir())), 0)
        self.assertEqual(len(list(self.extracted.iterdir())), 0)
        with self.assertRaises(HTTPException):
            main.get_document(document_id)
        self.assertEqual(list(self.staging.iterdir()), [])

    def test_upload_does_not_use_client_path_as_storage_path(self) -> None:
        result = self.call_upload(upload(r"..\outside\report.csv", b"A,B\n1,2\n"))
        document = result["documents"][0]
        self.assertEqual(document["name"], "report.csv")
        self.assertEqual([path.name for path in self.originals.iterdir()], [f"{document['id']}.csv"])


if __name__ == "__main__":
    unittest.main()
