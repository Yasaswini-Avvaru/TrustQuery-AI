import unittest

from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.main import app
from app.schemas.verification import VerificationCheckRequest
from app.services.verification import check


DOC_PDF = "a" * 32
DOC_CSV = "b" * 32


def pdf(text="Revenue was $100 USD in 2025.", filename="annual.pdf", document_id=DOC_PDF, period="2025", value="100", metric="Revenue", unit="USD"):
    return {
        "document_id": document_id, "filename": filename, "document_type": "pdf", "page_number": 1,
        "text": text, "metric": metric, "period": period, "value": value, "unit": unit,
    }


def request(answer, evidence, ids=None):
    return VerificationCheckRequest(question="Check the revenue figures", generated_answer=answer, evidence=evidence, document_ids=ids or list(dict.fromkeys(item["document_id"] for item in evidence)))


class VerificationTests(unittest.TestCase):
    def test_fully_supported_cited_claim(self):
        result = check(request("Revenue was $100 USD in 2025 [annual.pdf, page 1].", [pdf()]))
        self.assertEqual(result["overall_status"], "SUPPORTED")
        self.assertEqual(result["claims"][0]["status"], "SUPPORTED")
        self.assertTrue(result["claims"][0]["citation_present"])
        self.assertIn("numerical", result["claims"][0]["claim_categories"])
        self.assertIn("date", result["claims"][0]["claim_categories"])

    def test_partial_answer_keeps_supported_claim_and_excludes_unsupported(self):
        answer = "Revenue was $100 USD in 2025 [annual.pdf, page 1]. Profit was $40 USD in 2025."
        result = check(request(answer, [pdf()]))
        self.assertEqual(result["overall_status"], "PARTIALLY_SUPPORTED")
        self.assertEqual(len(result["claims"]), 2)
        self.assertIn("Revenue was $100", result["suggested_corrected_answer"])
        self.assertNotIn("Profit was", result["suggested_corrected_answer"])

    def test_unsupported_claim_returns_insufficient_and_no_fabricated_answer(self):
        result = check(request("Revenue was $999 USD in 2025.", [pdf()]))
        self.assertEqual(result["overall_status"], "CONFLICTING_EVIDENCE")
        self.assertIn("annual.pdf", result["suggested_corrected_answer"])

    def test_claim_without_relevant_evidence_is_insufficient(self):
        result = check(request("Operating margin was 12 percent in 2025.", [pdf()]))
        self.assertEqual(result["overall_status"], "INSUFFICIENT_EVIDENCE")
        self.assertIn("Insufficient evidence", result["suggested_corrected_answer"])

    def test_conflicting_values_for_same_metric_and_period_are_preserved(self):
        evidence = [
            pdf(text="Revenue was $100 USD in 2025.", value="100"),
            pdf(text="Revenue was $110 USD in 2025.", filename="revision.pdf", document_id=DOC_CSV, value="110"),
        ]
        result = check(request("Revenue was $100 USD in 2025 [annual.pdf, page 1].", evidence))
        self.assertEqual(result["overall_status"], "CONFLICTING_EVIDENCE")
        self.assertEqual(len(result["claims"][0]["contradicting_evidence"]), 2)
        self.assertEqual(len(result["contradictions"]), 1)
        self.assertIn("revision.pdf", result["contradictions"][0])

    def test_incorrect_arithmetic_is_recomputed_and_rejected(self):
        evidence = [{
            "document_id": DOC_CSV, "filename": "totals.csv", "document_type": "calculation",
            "metric": "Revenue", "text": "Revenue total was 140 USD in 2025.", "unit": "USD", "period": "2025",
            "calculation": {"operation": "sum", "operands": ["100", "50"], "result": "140", "unit": "USD", "period": "2025"},
        }]
        result = check(request("Revenue total was $140 USD in 2025.", evidence))
        self.assertEqual(result["overall_status"], "INSUFFICIENT_EVIDENCE")
        self.assertIn("recomputed value 150", result["claims"][0]["explanation"])

    def test_calculated_value_without_operands_is_qualified(self):
        evidence = [{
            "document_id": DOC_CSV, "filename": "totals.csv", "document_type": "calculation",
            "metric": "Revenue", "text": "SUM(Revenue) = 150.", "value": "150", "unit": "USD", "period": "2025",
            "source_references": [{"filename": "totals.csv", "row_number": 2, "column_names": ["Revenue"]}],
        }]
        result = check(request("Revenue was $150 USD in 2025 [totals.csv, row 2].", evidence))
        self.assertEqual(result["overall_status"], "PARTIALLY_SUPPORTED")
        self.assertIn("operands were not provided", result["claims"][0]["explanation"])
        self.assertIn("not independently recomputed", result["suggested_corrected_answer"])

    def test_incorrect_unit_and_different_period_are_not_supported(self):
        wrong_unit = check(request("Revenue was €100 EUR in 2025.", [pdf()]))
        self.assertEqual(wrong_unit["overall_status"], "CONFLICTING_EVIDENCE")
        old_period = check(request("Revenue was $100 USD in 2025.", [pdf(period="2024", text="Revenue was $100 USD in 2024.")]))
        self.assertEqual(old_period["overall_status"], "INSUFFICIENT_EVIDENCE")
        self.assertIn("different reporting period", old_period["claims"][0]["explanation"])

    def test_undated_claim_does_not_conflict_across_reporting_periods(self):
        evidence = [pdf(text="Revenue was $100 USD in 2025.", period="2025", value="100"), pdf(text="Revenue was $110 USD in 2024.", filename="prior.pdf", document_id=DOC_CSV, period="2024", value="110")]
        result = check(request("Revenue was $100 USD [annual.pdf, page 1].", evidence))
        self.assertEqual(result["overall_status"], "PARTIALLY_SUPPORTED")
        self.assertNotEqual(result["claims"][0]["status"], "CONFLICTING_EVIDENCE")
        self.assertIn("different reporting period", result["claims"][0]["explanation"])

    def test_missing_citation_is_partial_and_corrected_answer_adds_verified_reference(self):
        result = check(request("Revenue was $100 USD in 2025.", [pdf()]))
        self.assertEqual(result["overall_status"], "PARTIALLY_SUPPORTED")
        self.assertFalse(result["claims"][0]["citation_present"])
        self.assertIn("[annual.pdf, page 1]", result["suggested_corrected_answer"])

    def test_wrong_page_citation_is_not_accepted_as_verified(self):
        result = check(request("Revenue was $100 USD in 2025 [annual.pdf, page 4].", [pdf()]))
        self.assertEqual(result["overall_status"], "PARTIALLY_SUPPORTED")
        self.assertFalse(result["claims"][0]["citation_present"])
        self.assertIn("page 1", result["suggested_corrected_answer"])

    def test_opinion_is_not_treated_as_verified_fact(self):
        result = check(request("I believe revenue was $100 USD in 2025.", [pdf()]))
        self.assertEqual(result["claims"][0]["claim_type"], "opinion")
        self.assertEqual(result["overall_status"], "INSUFFICIENT_EVIDENCE")

    def test_invalid_evidence_and_document_ids_are_rejected(self):
        with self.assertRaises(ValidationError):
            request("Revenue was $100.", [{"document_id": DOC_PDF, "filename": "bad.pdf", "document_type": "pdf", "text": "Revenue 100"}])
        with self.assertRaises(ValidationError):
            VerificationCheckRequest(question="Check revenue", generated_answer="Revenue is 100.", evidence=[pdf()], document_ids=[DOC_CSV])

    def test_endpoint_returns_validated_result_and_rejects_bad_payload(self):
        client = TestClient(app)
        payload = {"question": "Check revenue", "generated_answer": "Revenue was $100 USD in 2025 [annual.pdf, page 1].", "evidence": [pdf()], "document_ids": [DOC_PDF]}
        response = client.post("/api/verification/check", json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["overall_status"], "SUPPORTED")
        invalid = client.post("/api/verification/check", json={"question": "x", "generated_answer": ""})
        self.assertEqual(invalid.status_code, 422)


if __name__ == "__main__":
    unittest.main()
