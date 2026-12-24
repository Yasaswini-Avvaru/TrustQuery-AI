import asyncio
import io
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from openpyxl import Workbook
from starlette.datastructures import UploadFile

from app import main
from app.api import tabular as tabular_api
from app.schemas.tabular import TabularQueryRequest
from app.services import storage, tabular


class TabularEngineTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parent / ".test-storage" / uuid4().hex
        self.root.mkdir(parents=True)
        self.originals, self.extracted, self.staging = [self.root / name for name in ("originals", "extracted", "staging")]
        for directory in (self.originals, self.extracted, self.staging): directory.mkdir()
        self.storage_patch = patch.multiple(storage, ORIGINALS_DIR=self.originals, EXTRACTED_DIR=self.extracted, STAGING_DIR=self.staging)
        self.storage_patch.start()
        self.csv_id = self.upload_csv()
        self.xlsx_id = self.upload_excel()

    def tearDown(self):
        self.storage_patch.stop()
        for directory in (self.originals, self.extracted, self.staging, self.root):
            for child in directory.iterdir():
                if child.is_file(): child.unlink()
        for directory in (self.originals, self.extracted, self.staging, self.root): directory.rmdir()

    def upload_csv(self):
        upload = UploadFile(filename="fictional_sales.csv", file=io.BytesIO(b"Year,Region,Revenue,Expense\n2025,East,100,40\n2025,West,200,80\n2026,East,300,120\n2026,West,,100\n"))
        return asyncio.run(main.upload_documents([upload]))["documents"][0]["id"]

    def upload_excel(self):
        book = Workbook(); sheet = book.active; sheet.title = "North"
        sheet.append(["Region", "Sales"]); sheet.append(["East", 10]); sheet.append(["West", 20])
        other = book.create_sheet("South"); other.append(["Region", "Sales"]); other.append(["East", 30])
        data = io.BytesIO(); book.save(data)
        upload = UploadFile(filename="fictional_regions.xlsx", file=io.BytesIO(data.getvalue()))
        return asyncio.run(main.upload_documents([upload]))["documents"][0]["id"]

    def run_query(self, question, worksheet=None):
        return tabular.query_document(self.csv_id, question, worksheet)

    def test_aggregate_operations(self):
        self.assertEqual(self.run_query("What is the total revenue?")["result"], 600)
        self.assertEqual(self.run_query("Calculate the average revenue")["result"], 200)
        self.assertEqual(self.run_query("Count the number of transactions")["result"], 4)
        self.assertEqual(self.run_query("What is the minimum revenue?")["result"], 100)
        self.assertEqual(self.run_query("What is the maximum revenue?")["result"], 300)

    def test_group_filter_and_source_references(self):
        answer = self.run_query("What is the total revenue by region?")
        self.assertEqual(answer["result"], [{"group": "East", "value": 400}, {"group": "West", "value": 200}])
        self.assertEqual(answer["source_references"][0]["row_number"], 2)
        filtered = self.run_query("What is the total revenue in 2025?")
        self.assertEqual(filtered["result"], 300)
        comparison = self.run_query("What is the total revenue where revenue is greater than 150?")
        self.assertEqual(comparison["result"], 500)

    def test_percentage_group_and_excel_worksheet_selection(self):
        shares = self.run_query("What percentage share of revenue by region?")
        self.assertAlmostEqual(shares["result"][0]["value"], 400 / 600 * 100)
        excel_answer = tabular.query_document(self.xlsx_id, "total sales", "South")
        self.assertEqual(excel_answer["result"], 30)
        self.assertEqual(excel_answer["source_references"][0]["cells"], {"B2": "Sales"})
        with self.assertRaisesRegex(tabular.TabularQueryError, "Select a worksheet"):
            tabular.query_document(self.xlsx_id, "total sales")

    def test_schema_missing_values_and_duplicate_report(self):
        schema = tabular.analyze_document(self.csv_id)
        revenue = next(column for column in schema["datasets"][0]["columns"] if column["name"] == "Revenue")
        self.assertEqual(revenue["missing_values"], 1)
        self.assertEqual(schema["datasets"][0]["row_count"], 4)

    def test_invalid_column_operation_and_zero_percentage(self):
        with self.assertRaisesRegex(tabular.TabularQueryError, "did not identify one"):
            self.run_query("What is the total assets?")
        with self.assertRaisesRegex(tabular.TabularQueryError, "supported calculation"):
            self.run_query("Tell me something about revenue")
        zero_id = asyncio.run(main.upload_documents([UploadFile(filename="zero.csv", file=io.BytesIO(b"Region,Revenue\nEast,0\nWest,0\n"))]))["documents"][0]["id"]
        with self.assertRaisesRegex(tabular.TabularQueryError, "total is zero"):
            tabular.query_document(zero_id, "percentage share of revenue by region")

    def test_api_validation_missing_document_and_analyze(self):
        self.assertEqual(tabular_api.get_schema(self.csv_id)["datasets"][0]["row_count"], 4)
        self.assertEqual(tabular_api.analyze(self.csv_id)["file_type"], "csv")
        with self.assertRaises(HTTPException) as error:
            tabular_api.query(TabularQueryRequest(document_id="0" * 32, question="total revenue"))
        self.assertEqual(error.exception.status_code, 404)
        with self.assertRaises(HTTPException) as malformed:
            tabular_api.get_schema("../../outside")
        self.assertEqual(malformed.exception.status_code, 404)
        with self.assertRaises(Exception):
            TabularQueryRequest(document_id="bad", question="sum revenue")


if __name__ == "__main__":
    unittest.main()
