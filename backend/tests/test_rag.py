import shutil
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import numpy as np
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import main
from app.api import rag as rag_api
from app.schemas.rag import SearchRequest
from app.services import storage
from app.services.rag import chunking, embeddings, llm, vector_store


def fixed_embedding(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> np.ndarray:
    vectors = []
    for text in texts:
        normalized = text.lower()
        if "unrelated query" in normalized:
            vectors.append([-1.0, 0.0])
        elif "threshold query" in normalized:
            vectors.append([0.5, 0.8660254])
        elif "revenue" in normalized:
            vectors.append([1.0, 0.0])
        else:
            vectors.append([0.0, 1.0])
    return np.asarray(vectors, dtype=np.float32)


class RagTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(__file__).resolve().parent / ".test-storage" / uuid4().hex
        self.root.mkdir(parents=True)
        self.originals = self.root / "originals"
        self.extracted = self.root / "extracted"
        self.staging = self.root / "staging"
        self.index_root = self.root / "indexes"
        for directory in (self.originals, self.extracted, self.staging, self.index_root):
            directory.mkdir()
        self.storage_patch = patch.multiple(storage, ORIGINALS_DIR=self.originals, EXTRACTED_DIR=self.extracted, STAGING_DIR=self.staging)
        self.vector_patch = patch.object(vector_store, "INDEX_ROOT", self.index_root)
        self.storage_patch.start()
        self.vector_patch.start()

    def tearDown(self) -> None:
        self.vector_patch.stop()
        self.storage_patch.stop()
        shutil.rmtree(self.root)

    def put_pdf(self, document_id: str, text: str = "Fictional Northstar revenue was 120 credits in 2025.") -> None:
        metadata = {"id": document_id, "name": "northstar-fictional.pdf", "file_type": "pdf", "size_bytes": 10, "status": "completed"}
        extracted = {"file_type": "pdf", "page_count": 1, "pages": [{"page_number": 3, "text": text}]}
        source = self.staging / f"{document_id}.upload"
        source.write_bytes(b"fictional PDF placeholder")
        storage.save_document(metadata, extracted, source)

    def test_chunk_creation_overlaps_and_preserves_source_metadata(self) -> None:
        pages = [{"page_number": 2, "text": "one two three four five six seven eight nine ten"}]
        chunks = chunking.chunk_pdf_pages("a" * 32, "sample.pdf", pages, chunk_size=5, overlap=2)
        self.assertEqual([chunk["page_number"] for chunk in chunks], [2, 2, 2])
        self.assertEqual(chunks[0]["text"], "one two three four five")
        self.assertIn("four five", chunks[1]["text"])
        self.assertEqual(chunks[0]["filename"], "sample.pdf")
        self.assertEqual(chunks[0]["document_id"], "a" * 32)
        self.assertTrue(chunks[0]["chunk_id"])

    def test_chunking_skips_empty_and_duplicate_page_text(self) -> None:
        pages = [{"page_number": 1, "text": "   "}, {"page_number": 2, "text": "same words same words"}]
        chunks = chunking.chunk_pdf_pages("b" * 32, "sample.pdf", pages, chunk_size=2, overlap=0)
        self.assertEqual(len(chunks), 1)

    def test_embedding_generation_returns_normalized_float_vectors(self) -> None:
        class FakeModel:
            def encode(self, texts, **kwargs):
                self.options = kwargs
                return np.asarray([[0.6, 0.8] for _ in texts])

        model = FakeModel()
        with patch.object(embeddings, "_get_model", return_value=model):
            vectors = embeddings.embed_texts(["fictional financial evidence"])
        np.testing.assert_array_equal(vectors, np.asarray([[0.6, 0.8]], dtype=np.float32))
        self.assertAlmostEqual(float(np.linalg.norm(vectors[0])), 1.0)
        self.assertTrue(model.options["normalize_embeddings"])

    def test_gemini_embeddings_batch_and_use_retrieval_query_task(self) -> None:
        class FakeResponse:
            def __init__(self, body: dict) -> None:
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self) -> bytes:
                import json
                return json.dumps(self.body).encode("utf-8")

        requests = []

        def fake_urlopen(request, timeout):
            import json
            payload = json.loads(request.data.decode("utf-8"))
            requests.append((request, timeout, payload))
            vectors = [[3.0, 4.0] + [0.0] * 126 for _ in payload["requests"]]
            return FakeResponse({"embeddings": [{"values": vector} for vector in vectors]})

        env = {
            "RAG_EMBEDDING_PROVIDER": "gemini",
            "RAG_EMBEDDING_MODEL": "gemini-embedding-001",
            "RAG_EMBEDDING_DIMENSION": "128",
            "GEMINI_API_KEY": "fictional-test-key",
        }
        with patch.dict("os.environ", env), patch.object(embeddings.urllib.request, "urlopen", side_effect=fake_urlopen):
            vectors = embeddings.embed_texts([f"question {index}" for index in range(33)], task_type="RETRIEVAL_QUERY")

        self.assertEqual(vectors.shape, (33, 128))
        self.assertEqual(len(requests), 2)
        self.assertEqual([len(call[2]["requests"]) for call in requests], [32, 1])
        self.assertTrue(all(item["taskType"] == "RETRIEVAL_QUERY" for _, _, payload in requests for item in payload["requests"]))
        self.assertTrue(all(request.get_header("X-goog-api-key") for request, _, _ in requests))
        self.assertTrue(all("fictional-test-key" not in request.full_url for request, _, _ in requests))
        np.testing.assert_allclose(np.linalg.norm(vectors, axis=1), np.ones(33), atol=1e-6)

    def test_gemini_embeddings_fail_clearly_without_backend_key(self) -> None:
        with patch.dict("os.environ", {"RAG_EMBEDDING_PROVIDER": "gemini", "GEMINI_API_KEY": ""}):
            with self.assertRaisesRegex(embeddings.EmbeddingError, "GEMINI_API_KEY is not configured"):
                embeddings.embed_texts(["fictional document text"])

    def test_vector_index_search_reuse_and_unrelated_filter(self) -> None:
        doc_id = "c" * 32
        chunks = [{"chunk_id": "c-1", "document_id": doc_id, "filename": "fiction.pdf", "page_number": 4, "text": "Fictional revenue was 120 credits."}]
        with patch.object(vector_store, "embed_texts", side_effect=fixed_embedding) as encoder:
            first = vector_store.index_document(doc_id, "fiction.pdf", chunks)
            self.assertEqual(encoder.call_count, 1)
            repeated = vector_store.index_document(doc_id, "fiction.pdf", chunks)
            self.assertEqual(encoder.call_count, 1)
            rejected_by_strict_threshold = vector_store.search("threshold query", 3, 0.75)
            accepted_at_configured_threshold = vector_store.search("threshold query", 3, 0.2)
            relevant = vector_store.search("What was revenue?", 3, 0.2)
            unrelated = vector_store.search("unrelated query", 3, 0.3)
        self.assertFalse(first["reused"])
        self.assertTrue(repeated["reused"])
        self.assertEqual(encoder.call_count, 5)
        self.assertEqual(rejected_by_strict_threshold, [])
        self.assertAlmostEqual(accepted_at_configured_threshold[0]["similarity"], 0.5, places=5)
        self.assertEqual(relevant[0]["page_number"], 4)
        self.assertEqual(relevant[0]["filename"], "fiction.pdf")
        self.assertEqual(unrelated, [])

    def test_index_delete_only_removes_selected_document_and_keeps_pdf(self) -> None:
        first_id, second_id = "d" * 32, "e" * 32
        self.put_pdf(first_id)
        self.put_pdf(second_id)
        first_chunks = [{"chunk_id": "d-1", "document_id": first_id, "filename": "northstar-fictional.pdf", "page_number": 3, "text": "Fictional revenue was 120 credits."}]
        second_chunks = [{"chunk_id": "e-1", "document_id": second_id, "filename": "northstar-fictional.pdf", "page_number": 3, "text": "Fictional expenses were 30 credits."}]
        with patch.object(vector_store, "embed_texts", side_effect=fixed_embedding):
            vector_store.index_document(first_id, "northstar-fictional.pdf", first_chunks)
            vector_store.index_document(second_id, "northstar-fictional.pdf", second_chunks)
        self.assertTrue(vector_store.delete_index(first_id))
        self.assertIsNotNone(storage.get_document(first_id))
        self.assertEqual(vector_store.get_status(first_id), "Pending")
        self.assertEqual(vector_store.get_status(second_id), "Indexed")
        with patch.object(vector_store, "embed_texts", side_effect=fixed_embedding):
            matches = vector_store.search("expenses", 2, 0.2)
        self.assertEqual([item["document_id"] for item in matches], [second_id])

    def test_missing_document_and_non_pdf_index_requests(self) -> None:
        with self.assertRaises(HTTPException) as missing:
            rag_api.index_pdf_document("f" * 32)
        self.assertEqual(missing.exception.status_code, 404)
        document_id = "a" * 32
        storage.save_document(
            {"id": document_id, "name": "fiction.csv", "file_type": "csv"},
            {"file_type": "csv", "rows": []},
            self._source_file(document_id),
        )
        with self.assertRaises(HTTPException) as wrong_type:
            rag_api.index_pdf_document(document_id)
        self.assertEqual(wrong_type.exception.status_code, 400)

    def test_index_endpoint_indexes_extracted_pdf_pages_and_sets_status(self) -> None:
        document_id = "b" * 32
        self.put_pdf(document_id)
        with patch.object(vector_store, "embed_texts", side_effect=fixed_embedding):
            result = rag_api.index_pdf_document(document_id)
            matches = vector_store.search("revenue", 2, 0.2)
        self.assertEqual(result["status"], "Indexed")
        self.assertEqual(vector_store.get_status(document_id), "Indexed")
        self.assertEqual(matches[0]["page_number"], 3)

    def test_index_endpoint_records_embedding_failure(self) -> None:
        document_id = "9" * 32
        self.put_pdf(document_id)
        with patch.object(vector_store, "embed_texts", side_effect=embeddings.EmbeddingError("model unavailable")):
            with self.assertRaises(HTTPException) as unavailable:
                rag_api.index_pdf_document(document_id)
        self.assertEqual(unavailable.exception.status_code, 503)
        self.assertEqual(vector_store.get_status(document_id), "Failed")

    def _source_file(self, document_id: str) -> Path:
        path = self.staging / f"{document_id}.upload"
        path.write_text("fictional sample", encoding="utf-8")
        return path

    def test_answer_generation_formats_only_valid_retrieved_citations(self) -> None:
        evidence = [{"chunk_id": "x", "document_id": "a" * 32, "filename": "fictional-report.pdf", "page_number": 3, "text": "Fictional revenue was 120 credits.", "similarity": 0.91}]
        with patch.object(llm, "generate_raw_answer", return_value="Fictional revenue was 120 credits. [S1]"):
            answer, citations = llm.answer_question("What was revenue?", evidence)
        self.assertEqual(answer, "Fictional revenue was 120 credits. [fictional-report.pdf, page 3]")
        self.assertEqual(citations, evidence)

    def test_answer_rejects_missing_or_invented_citation_labels(self) -> None:
        evidence = [{"filename": "fictional.pdf", "page_number": 1}]
        for output in ("Revenue was 120 credits.", "Revenue was 120 credits. [S9]"):
            with self.assertRaises(llm.AnswerValidationError):
                llm.validate_and_format_answer(output, evidence)

    def test_fy2025_consolidated_revenue_is_answered_with_page_two_citation(self) -> None:
        question = "What was the company’s revenue in FY2025?"
        evidence = [{
            "chunk_id": "northstar-p2",
            "document_id": "a" * 32,
            "filename": "northstar-fy2025-synthetic-financial-report.pdf",
            "page_number": 2,
            "text": "FY2025 revenue mix by segment. Consolidated revenue: $128.4 million.",
            "similarity": 0.75,
        }]
        request = SearchRequest(question=question)
        with patch.object(vector_store, "search", return_value=evidence), \
                patch.object(llm, "generate_raw_answer", side_effect=AssertionError("direct supported fact should not depend on provider formatting")):
            result = rag_api.ask_documents(request)

        self.assertEqual(result["answer"], "The FY2025 consolidated revenue was $128.4 million [northstar-fy2025-synthetic-financial-report.pdf, page 2]")
        self.assertEqual(result["citations"], evidence)

        verification = TestClient(main.app).post("/api/verification/check", json={
            "question": question,
            "generated_answer": result["answer"],
            "document_ids": ["a" * 32],
            "evidence": [{**evidence[0], "document_type": "pdf"}],
        })
        self.assertEqual(verification.status_code, 200)
        self.assertEqual(verification.json()["overall_status"], "SUPPORTED")

    def test_fy2025_revenue_without_direct_amount_remains_insufficient(self) -> None:
        question = "What was the company’s revenue in FY2025?"
        evidence = [{
            "chunk_id": "northstar-p2",
            "document_id": "a" * 32,
            "filename": "northstar-fy2025-synthetic-financial-report.pdf",
            "page_number": 2,
            "text": "The report discusses FY2025 revenue trends but gives no revenue amount.",
            "similarity": 0.75,
        }]
        with patch.object(llm, "generate_raw_answer", return_value=llm.INSUFFICIENT_EVIDENCE):
            answer, citations = llm.answer_question(question, evidence)
        self.assertEqual(answer, llm.INSUFFICIENT_EVIDENCE)
        self.assertEqual(citations, [])

    def test_ask_returns_exact_insufficient_answer_without_calling_llm(self) -> None:
        request = SearchRequest(question="What happened in 2028?")
        with patch.object(vector_store, "search", return_value=[]), patch.object(llm, "answer_question") as answer:
            result = rag_api.ask_documents(request)
        self.assertEqual(result["answer"], llm.INSUFFICIENT_EVIDENCE)
        self.assertEqual(result["evidence"], [])
        answer.assert_not_called()

    def test_ask_reports_llm_provider_failure_as_service_unavailable(self) -> None:
        request = SearchRequest(question="What is fictional revenue?")
        evidence = [{"chunk_id": "x", "document_id": "a" * 32, "filename": "fictional.pdf", "page_number": 1, "text": "Fictional revenue is 12.", "similarity": 0.9}]
        with patch.object(vector_store, "search", return_value=evidence), patch.object(llm, "answer_question", side_effect=llm.LLMProviderError("provider is not configured")):
            with self.assertRaises(HTTPException) as unavailable:
                rag_api.ask_documents(request)
        self.assertEqual(unavailable.exception.status_code, 503)

    def test_ask_reports_answer_citation_validation_failure_separately(self) -> None:
        request = SearchRequest(question="What is fictional revenue?")
        evidence = [{"chunk_id": "x", "document_id": "a" * 32, "filename": "fictional.pdf", "page_number": 1, "text": "Fictional revenue is 12.", "similarity": 0.9}]
        with patch.object(vector_store, "search", return_value=evidence), \
                patch.object(llm, "answer_question", side_effect=llm.AnswerValidationError("citation missing")):
            with self.assertRaises(HTTPException) as invalid_answer:
                rag_api.ask_documents(request)
        self.assertEqual(invalid_answer.exception.status_code, 502)

    def test_request_validation_and_retrieval_errors(self) -> None:
        with self.assertRaises(ValidationError):
            SearchRequest(question=" ", top_k=0)
        with self.assertRaises(HTTPException) as invalid_id:
            rag_api.delete_pdf_index("../../outside")
        self.assertEqual(invalid_id.exception.status_code, 404)
        with patch.object(vector_store, "search", side_effect=vector_store.VectorStoreError("failed")):
            with self.assertRaises(HTTPException) as unavailable:
                rag_api.search_documents(SearchRequest(question="What is revenue?"))
        self.assertEqual(unavailable.exception.status_code, 503)

    def test_provider_failure_is_handled_without_exposing_credentials(self) -> None:
        evidence = [{"filename": "fictional.pdf", "page_number": 1, "text": "Fictional revenue is 12."}]
        env = {"LLM_PROVIDER": "gemini", "LLM_MODEL": "gemini-3.8-flash", "GEMINI_API_KEY": "not-a-real-test-key"}
        with patch.dict("os.environ", env), patch.object(llm, "_request_json", side_effect=llm.LLMProviderError("offline")):
            with self.assertRaises(llm.LLMProviderError) as error:
                llm.generate_raw_answer("What is revenue?", evidence)
        self.assertNotIn(env["GEMINI_API_KEY"], str(error.exception))

    def test_provider_http_error_reports_status_without_exposing_credentials(self) -> None:
        failure = urllib.error.HTTPError("https://provider.invalid", 403, "forbidden", {}, None)
        with patch("urllib.request.urlopen", side_effect=failure):
            with self.assertRaises(llm.LLMProviderError) as error:
                llm._request_json("https://provider.invalid", {}, {})
        self.assertEqual(str(error.exception), "The LLM provider returned HTTP 403.")

    def test_provider_timeout_has_a_specific_error_without_request_details(self) -> None:
        with patch("urllib.request.urlopen", side_effect=TimeoutError):
            with self.assertRaises(llm.LLMProviderError) as error:
                llm._request_json("https://provider.invalid", {}, {}, provider="Gemini")
        self.assertEqual(str(error.exception), "The Gemini provider timed out after 90 seconds.")

    def test_provider_connection_failure_has_a_specific_error(self) -> None:
        failure = urllib.error.URLError(ConnectionRefusedError())
        with patch("urllib.request.urlopen", side_effect=failure):
            with self.assertRaises(llm.LLMProviderError) as error:
                llm._request_json("https://provider.invalid", {}, {}, provider="Gemini")
        self.assertIn("Could not connect to the Gemini provider", str(error.exception))

    def test_provider_retries_temporary_503_and_returns_success(self) -> None:
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self) -> bytes:
                return b'{"ok": true}'

        unavailable = urllib.error.HTTPError("https://provider.invalid", 503, "unavailable", {}, None)
        with patch("urllib.request.urlopen", side_effect=[unavailable, FakeResponse()]) as request, \
                patch.object(llm.time, "sleep") as sleep:
            result = llm._request_json("https://provider.invalid", {}, {}, provider="Gemini")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(request.call_count, 2)
        sleep.assert_called_once_with(1.0)

    def test_gemini_provider_response_is_parsed(self) -> None:
        env = {"LLM_PROVIDER": "gemini", "LLM_MODEL": "gemini-3.8-flash", "GEMINI_API_KEY": "fictional-test-key"}
        response = {"candidates": [{"content": {"parts": [{"text": "Fictional revenue was 120 credits. [S1]"}]}}]}
        with patch.dict("os.environ", env), patch.object(llm, "_request_json", return_value=response) as request:
            answer = llm.generate_raw_answer("What was revenue?", [{"filename": "fictional.pdf", "page_number": 3, "text": "Revenue was 120."}])
        self.assertEqual(answer, "Fictional revenue was 120 credits. [S1]")
        self.assertIn("gemini-3.8-flash:generateContent", request.call_args.args[0])

    def test_ask_json_request_reaches_gemini_and_returns_its_answer(self) -> None:
        question = "How many fictional growing beds are available?"
        evidence = [{
            "chunk_id": "sample-1",
            "document_id": "a" * 32,
            "filename": "fictional-garden.pdf",
            "page_number": 3,
            "text": "The fictional garden has 24 individual growing beds.",
            "similarity": 0.42,
        }]
        gemini_response = {
            "candidates": [{"content": {"parts": [{"text": "The garden has 24 individual growing beds. [S1]"}]}}]
        }
        env = {
            "LLM_PROVIDER": "gemini",
            "LLM_MODEL": "gemini-3.8-flash",
            "GEMINI_API_KEY": "fictional-test-key",
        }
        with patch.dict("os.environ", env), \
                patch.object(vector_store, "search", return_value=evidence), \
                patch.object(llm, "_request_json", return_value=gemini_response) as gemini_request:
            response = TestClient(main.app).post(
                "/api/rag/ask",
                json={"question": question, "top_k": 3},
            )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["question"], question)
        self.assertEqual(body["answer"], "The garden has 24 individual growing beds. [fictional-garden.pdf, page 3]")
        self.assertEqual(body["citations"][0]["page_number"], 3)
        prompt = gemini_request.call_args.args[1]["contents"][0]["parts"][0]["text"]
        self.assertIn(f"Question: {question}", prompt)

    def test_openapi_ask_schema_has_paste_ready_json_example(self) -> None:
        schema = TestClient(main.app).get("/openapi.json").json()
        request_schema = schema["components"]["schemas"]["SearchRequest"]
        self.assertEqual(
            request_schema["examples"][0],
            {"question": "How many individual growing beds are available?", "top_k": 3},
        )


if __name__ == "__main__":
    unittest.main()
