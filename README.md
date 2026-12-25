# TrustQuery AI

TrustQuery AI is a React/Vite/Tailwind dashboard with a FastAPI backend for PDF, Excel, and CSV documents. PDF reports can be indexed for cited RAG answers. Excel and CSV files can be queried with deterministic Pandas calculations.

## Project layout

```text
backend/
  app/
    api/                 # RAG, tabular, hybrid, and verification routes
    schemas/             # Validated API request/response models
    services/            # Extraction, storage, RAG, tabular, hybrid, verification
    main.py              # FastAPI application and document endpoints
  tests/                 # Document, RAG, tabular, hybrid, and verification tests
  requirements.txt
frontend/
  src/
    components/          # Dashboard, document manager, RAG and tabular UI
    services/api.js      # Backend API client
```

## Requirements

- Python 3.10 or newer
- Node.js 18 or newer and npm

## Run locally

From the project root, start the backend:

```powershell
cd backend
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
uvicorn app.main:app --reload --port 8000
```

In a second terminal, start the frontend:

```powershell
cd frontend
npm install
Copy-Item .env.example .env
npm run dev
```

Open `http://localhost:5173`. The backend health endpoint is `http://127.0.0.1:8000/api/health`; interactive API documentation is at `http://127.0.0.1:8000/docs`.

## Environment configuration

`frontend/.env` accepts `VITE_API_BASE_URL` (default `http://127.0.0.1:8000`). `backend/.env` accepts `CORS_ORIGINS` (comma-separated), `MAX_UPLOAD_SIZE_MB` (default 25), and `DOCUMENT_STORAGE_DIR` (default `backend/storage`). RAG settings include `RAG_CHUNK_SIZE`, `RAG_CHUNK_OVERLAP`, `RAG_TOP_K`, `RAG_MIN_SIMILARITY`, `RAG_EMBEDDING_PROVIDER`, `RAG_EMBEDDING_MODEL`, and `RAG_EMBEDDING_DIMENSION`. The local default uses Sentence Transformers. For Render Free, set `RAG_EMBEDDING_PROVIDER=gemini`, `RAG_EMBEDDING_MODEL=gemini-embedding-001`, and `RAG_EMBEDDING_DIMENSION=768`; this sends embedding generation to Gemini instead of loading the PyTorch model in the 512 MB backend. It requires a valid `GEMINI_API_KEY` configured only on the backend. OpenAI-compatible Chat Completions can use `LLM_PROVIDER=openai`, `OPENAI_API_KEY`, and optional `OPENAI_BASE_URL`. API keys must never be placed in frontend variables. Changing the embedding provider/model requires re-indexing PDFs because vectors from different models cannot be mixed.

## API endpoints

- `GET /api/health`
- `POST /api/documents/upload` — multipart `files`; supports PDF, XLSX, and CSV.
- `GET /api/documents`, `GET /api/documents/{document_id}`, `GET /api/documents/{document_id}/status`, `DELETE /api/documents/{document_id}`
- `POST /api/rag/index/{document_id}`, `DELETE /api/rag/index/{document_id}`
- `POST /api/rag/search`, `POST /api/rag/ask`
- `GET /api/tabular/schema/{document_id}`
- `POST /api/tabular/analyze/{document_id}`
- `POST /api/tabular/query` — JSON fields: `document_id`, `question`, optional `worksheet`.
- `POST /api/hybrid/ask` — JSON fields: `question`, `document_ids`, optional `conversation_context`.
- `POST /api/verification/check` — JSON fields: `question`, `generated_answer`, `evidence`, and `document_ids`.

## Tabular calculations

The tabular service reads the Phase 2 extracted CSV rows and Excel worksheets. It supports SUM, AVERAGE, COUNT, MIN, MAX, group totals and averages, highest/lowest group, percentage share, year/value filters, and numeric comparison filters. Arithmetic uses an allowlisted Pandas path; it never executes generated Python or asks an LLM to calculate. Missing values are excluded from numeric operations. Duplicate rows are retained and reported in schema analysis. A multi-sheet workbook requires a worksheet selection unless the question names a sheet.

Each answer returns the original question, operation, formula, result, explanation, assumptions, and source references. CSV sources use physical row numbers; Excel references include worksheet and cells. Reference lists are capped at 200 rows, with that limit stated in assumptions.

The hybrid endpoint classifies a request as PDF, tabular, both, or clarification. It retrieves only from the selected and indexed PDFs and runs deterministic calculations only against selected spreadsheets. Cross-source target checks calculate actual minus target in Python and only compare when the evidence identifies compatible units and periods; otherwise the response includes a limitation. PDF answers use the configured LLM provider with validated citations. Tabular and cross-source answers preserve source IDs, PDF pages, worksheet/cell or CSV row references, and formulas. Conversation context may clarify a follow-up, but is not treated as evidence.

The verification endpoint splits an answer into factual clauses, checks numeric and textual matches against only the supplied evidence, validates explicit calculation operands using an allowlist (sum, average, count, min, max, difference, percentage), and checks citation locators. It returns `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONFLICTING_EVIDENCE`, or `INSUFFICIENT_EVIDENCE` per claim and overall. Conflicting values remain attributed to their respective sources. Unsupported claims are omitted from the suggested corrected answer; conflicting claims are qualified without selecting an authority. This is evidence validation, not a guarantee of correctness.

The dashboard shares its document list across overview metrics, document management, unified source selection, and spreadsheet analysis. Desktop navigation uses a sidebar and collapses to a horizontal mobile menu. The unified assistant keeps recent turns in session and sends them as optional context; evidence remains limited to the currently selected documents. PDF-only, spreadsheet-only, and hybrid answer panels all use the verification endpoint.

Manual check after uploading a fictional spreadsheet in the dashboard:

```powershell
$id = "paste-document-id-here" # from GET /api/documents
Invoke-RestMethod "http://127.0.0.1:8000/api/tabular/schema/$id"
Invoke-RestMethod -Method Post -ContentType "application/json" -Body (@{ document_id = $id; question = "What is the total revenue by region?" } | ConvertTo-Json) http://127.0.0.1:8000/api/tabular/query
```

The unified dashboard automatically sends the generated answer and returned evidence records to verification. To call it directly, submit a question, answer, and evidence records that carry document IDs and real source locators:

```powershell
$verification = @{
  question = "What was the 2025 revenue?"
  generated_answer = 'Revenue was $100 USD in 2025 [annual.pdf, page 1].'
  document_ids = @($id)
  evidence = @(@{
    document_id = $id; filename = "annual.pdf"; document_type = "pdf"
    page_number = 1; text = "Revenue was $100 USD in 2025."; metric = "Revenue"
    period = "2025"; unit = "USD"; value = 100
  })
} | ConvertTo-Json -Depth 6
Invoke-RestMethod -Method Post -ContentType "application/json" -Body $verification http://127.0.0.1:8000/api/verification/check
```

Verification compares explicit units and periods and recomputes only supplied calculation operands. It does not independently re-read source files or semantically prove arbitrary paraphrases. Evidence quality and locator accuracy depend on the supplied records.

## RAG configuration

PDF text is split into overlapping page-aware chunks, embedded with Sentence Transformers, and stored in per-document FAISS indexes. Retrieval filters matches below `RAG_MIN_SIMILARITY`. Re-indexing unchanged content with the same embedding model reuses its index. Deleting only a RAG index leaves the uploaded document and extracted content intact.

## Tests

Run all backend tests from `backend/`:

```powershell
python -m unittest discover -s tests -v
```

Build the frontend from `frontend/`:

```powershell
npm run build
```
