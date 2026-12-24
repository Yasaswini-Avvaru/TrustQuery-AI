# TRUSTQUERY AI
## Software Development Specification (Spec Sheet)

**Version:** 1.0  
**Project Type:** AI-powered Document Intelligence Platform  
**Hackathon Problem Statement:** PS-05 – Hallucination-Resistant Tabular + Text Financial/Legal QA

---

# 1. PROJECT OVERVIEW

## 1.1 Project Description

TrustQuery AI is an intelligent document question-answering platform that enables users to upload financial documents and ask questions using natural language.

The application processes both structured and unstructured information.

Structured information includes:
- Excel spreadsheets
- CSV files
- Financial tables
- Numerical records

Unstructured information includes:
- PDF reports
- Financial statements
- Legal agreements
- Contracts and policies

The system combines Retrieval-Augmented Generation (RAG), structured data processing, deterministic calculations and evidence verification to generate reliable answers.

Unlike ordinary AI chatbots, TrustQuery AI must not generate unsupported information. When the uploaded documents do not contain sufficient evidence, the system must clearly communicate that it cannot answer.

## 1.2 Main Objective

Build an AI assistant that:

1. Understands questions involving financial and textual information.
2. Retrieves relevant information from uploaded documents.
3. Performs accurate numerical calculations.
4. Verifies generated answers against source evidence.
5. Provides citations for its answers.
6. Detects missing or conflicting information.
7. Avoids hallucinations by refusing unsupported answers.

---

# 2. TARGET USERS

- Students and researchers analysing financial reports.
- Business analysts.
- Accountants and finance professionals.
- People reviewing financial documents.
- Legal-document reviewers.

The hackathon prototype will initially focus on financial document analysis.

---

# 3. CORE FUNCTIONAL REQUIREMENTS

## MODULE 1: USER INTERFACE AND DOCUMENT UPLOAD

### Features

- Provide a modern dashboard.
- Allow users to upload PDF, XLSX and CSV files.
- Support multiple documents in one workspace.
- Display uploaded document names.
- Display file type and processing status.
- Allow users to remove documents.
- Show upload and processing progress.
- Display meaningful errors for unsupported or corrupted files.

### Supported formats

- PDF
- XLSX
- CSV

### Validation

- Validate file extensions and actual file content.
- Set configurable file-size limits.
- Reject unsupported or corrupted documents.
- Prevent unsafe file processing.
- Keep uploaded files isolated between user workspaces.

---

## MODULE 2: DOCUMENT PROCESSING ENGINE

### Objective

Extract useful information from uploaded documents and prepare it for retrieval.

### PDF Processing

- Extract text from PDF files.
- Identify page numbers.
- Preserve paragraph boundaries where possible.
- Extract tables where possible.
- Handle scanned PDFs using OCR as an optional enhancement.
- Preserve source references for extracted content.

### Excel Processing

- Read worksheets.
- Extract column names.
- Extract rows and numerical values.
- Identify data types.
- Preserve sheet names and cell references.
- Handle empty cells and missing values.

### CSV Processing

- Read structured records.
- Identify column names and data types.
- Validate numerical columns.
- Handle missing and malformed records.

### Expected Output

A normalized document representation containing:

- Document ID
- Document name
- File type
- Extracted content
- Tables and records
- Page or sheet information
- Source metadata

---

## MODULE 3: HYBRID QUESTION-ANSWERING ENGINE

### Objective

Determine whether a question requires textual retrieval, numerical processing or both.

### Query Classification

Classify user questions into:

1. Text-based questions
2. Numerical questions
3. Comparison questions
4. Multi-document questions
5. Unsupported or unrelated questions

### Text-Based Question Processing

Use RAG to:

- Split extracted text into meaningful chunks.
- Generate embeddings.
- Store embeddings in a vector database.
- Retrieve relevant document passages.
- Provide retrieved evidence to the LLM.

### Tabular Question Processing

Use Python and Pandas to:

- Filter records.
- Calculate totals.
- Calculate averages.
- Compare numerical values.
- Calculate percentage changes.
- Identify maximum and minimum values.
- Perform basic financial calculations.

Use SQL where structured querying provides an advantage.

### Hybrid Questions

For questions requiring both text and tabular information:

- Retrieve relevant textual evidence.
- Retrieve relevant spreadsheet information.
- Perform calculations separately.
- Combine the results.
- Verify that the final answer is supported by the available sources.

---

## MODULE 4: HALLUCINATION DETECTION AND VERIFICATION

This is the most important module of TrustQuery AI.

### Feature 1: Evidence Verification

Every factual claim in the answer must be supported by retrieved evidence.

### Feature 2: Numerical Verification

- Perform calculations using deterministic Python functions.
- Compare calculated results against extracted source values where applicable.
- Avoid relying on the LLM for important arithmetic.
- Display calculation steps when relevant.

### Feature 3: Citation Verification

Every answer should provide appropriate references:

For PDF:
- Document name
- Page number
- Relevant paragraph or section

For Excel:
- File name
- Worksheet name
- Relevant cell or row references

For CSV:
- File name
- Relevant columns and row references

### Feature 4: Missing Evidence Detection

If the requested information is unavailable, return:

"I could not find sufficient supporting information in the uploaded documents to answer this question."

### Feature 5: Contradiction Detection

If two documents contain conflicting values:

- Identify the conflicting information.
- Display both source references.
- Explain that the sources disagree.
- Do not silently select an arbitrary value.

### Feature 6: Confidence and Evidence Status

Display an evidence status such as:

- Supported
- Partially Supported
- Conflicting Evidence
- Insufficient Evidence

Do not present an arbitrary LLM-generated confidence percentage as a guarantee of correctness.

---

# 4. USER INTERFACE REQUIREMENTS

## 4.1 Landing Page

Display:

- TrustQuery AI branding.
- Project introduction.
- Main features.
- How it works.
- Get Started button.

## 4.2 Main Dashboard

Include:

- Sidebar navigation.
- Document upload section.
- Uploaded document list.
- Document processing status.
- Question-answering workspace.
- Recent questions.

## 4.3 Chat Interface

The user should be able to:

- Ask questions in natural language.
- View AI-generated answers.
- See citations and source references.
- View calculation explanations.
- Ask follow-up questions.
- Continue asking questions about uploaded documents.

## 4.4 Evidence Panel

When an answer is generated, provide a dedicated evidence panel.

Display:

- Source document.
- Page or worksheet.
- Relevant extracted passage or table values.
- Calculation steps, where applicable.
- Evidence status.

## 4.5 Analytics / Verification Dashboard

Display:

- Total questions asked.
- Supported answers.
- Partially supported answers.
- Questions rejected due to insufficient evidence.
- Conflicting evidence cases.

These statistics must be calculated from actual application events, not fabricated.

---

# 5. TECHNOLOGY STACK

## Frontend

- React.js
- Tailwind CSS
- JavaScript
- Axios or Fetch API
- React Router

## Backend

- Python
- FastAPI
- Pydantic

## AI and LLM

- Gemini API or another available LLM.
- Sentence Transformers for embeddings.
- LangChain or LlamaIndex for retrieval orchestration.

## Document Processing

- PyMuPDF for PDF extraction.
- OpenPyXL for Excel processing.
- Pandas for structured data.
- Python CSV module for CSV processing.
- OCR library as an optional extension.

## Vector Database

- FAISS or ChromaDB.

## Database

- MongoDB for document metadata, workspaces and chat history.

## File Storage

- Local storage during development.
- Object storage as an optional deployment enhancement.

## Development Tools

- VS Code
- Git
- GitHub
- Postman
- Python virtual environment

---

# 6. SYSTEM ARCHITECTURE

The application should follow this processing flow:

USER
  |
  v
REACT FRONTEND
  |
  v
FASTAPI BACKEND
  |
  v
DOCUMENT UPLOAD AND VALIDATION
  |
  v
DOCUMENT PROCESSING ENGINE
  |
  +-------------------------+
  |                         |
  v                         v
TEXT EXTRACTION         TABULAR EXTRACTION
  |                         |
  v                         v
TEXT CHUNKING           DATA NORMALIZATION
  |                         |
  v                         v
EMBEDDING GENERATION    PANDAS / SQL ENGINE
  |                         |
  v                         |
VECTOR DATABASE             |
  |                         |
  +------------+------------+
               |
               v
        QUERY CLASSIFICATION
               |
               v
         HYBRID REASONING
               |
               v
       EVIDENCE VERIFICATION
               |
               v
       HALLUCINATION GUARD
               |
               v
         FINAL AI ANSWER
               |
               v
       FRONTEND RESPONSE
               |
               v
       ANSWER + CITATIONS

---

# 7. BACKEND API REQUIREMENTS

Implement the following REST API endpoints.

### Document APIs

POST /api/documents/upload

Upload and validate documents.

GET /api/documents

Retrieve uploaded documents in the current workspace.

GET /api/documents/{document_id}

Retrieve document details and processing status.

DELETE /api/documents/{document_id}

Delete a document and its associated indexed data.

### Question-Answering APIs

POST /api/chat/ask

Accept a question and return an evidence-backed answer.

POST /api/chat/follow-up

Handle follow-up questions using the current conversation and document context.

GET /api/chat/history

Retrieve conversation history for the current workspace.

### Verification APIs

POST /api/verification/check

Check whether a proposed answer is supported by available evidence.

GET /api/analytics

Retrieve actual verification and question statistics.

### Processing APIs

POST /api/documents/{document_id}/process

Start document processing or retry a failed processing job.

GET /api/documents/{document_id}/status

Check processing progress.

All APIs must validate inputs and return consistent error responses.

---

# 8. DATABASE DESIGN

Create the following collections or equivalent database tables.

## Documents

- document_id
- workspace_id
- file_name
- file_type
- upload_timestamp
- processing_status
- storage_reference

## Document Chunks

- chunk_id
- document_id
- chunk_content
- page_number
- section_name
- embedding_reference

## Tabular Data

- table_id
- document_id
- sheet_name
- column_names
- records
- source_references

## Conversations

- conversation_id
- workspace_id
- created_at

## Messages

- message_id
- conversation_id
- question
- answer
- evidence_status
- citations
- created_at

## Verification Records

- verification_id
- message_id
- verification_status
- evidence_references
- validation_details

Do not store unnecessary sensitive document contents in logs.

---

# 9. IMPORTANT INNOVATION FEATURES

The following features should distinguish TrustQuery AI from an ordinary PDF chatbot.

### 1. Evidence-First Answering

The system should prioritize source evidence over fluent AI-generated responses.

### 2. Dual-Engine Intelligence

Use a text retrieval engine and a numerical processing engine instead of forcing every question through an LLM.

### 3. Automatic Numerical Verification

Perform calculations independently and show the results with their source references.

### 4. Intelligent Abstention

The system should know when the uploaded information is insufficient and avoid guessing.

### 5. Cross-Document Verification

Identify discrepancies between multiple uploaded documents and highlight the conflicting evidence.

---

# 10. NON-FUNCTIONAL REQUIREMENTS

### Performance

- Process normal-sized documents within a reasonable time.
- Display processing status.
- Avoid reprocessing unchanged documents unnecessarily.
- Keep chat responses responsive.

### Reliability

- Handle extraction errors.
- Handle API failures.
- Handle missing values.
- Handle empty documents.
- Avoid returning fabricated answers when a service fails.

### Security

- Validate uploads.
- Isolate workspace data.
- Restrict access to documents.
- Avoid exposing API keys.
- Use environment variables for secrets.
- Do not execute uploaded content as code.
- Provide safe deletion of documents and their indexed data.

### Maintainability

- Use modular backend architecture.
- Separate AI logic from API routes.
- Separate document processing from retrieval.
- Write reusable verification functions.
- Maintain clear documentation.

---

# 11. PROJECT DEVELOPMENT PHASES

## Phase 1: Foundation

- Set up React frontend.
- Set up FastAPI backend.
- Configure project structure.
- Establish frontend-backend communication.

## Phase 2: Document Processing

- Implement PDF upload and extraction.
- Implement Excel processing.
- Implement CSV processing.
- Store extracted content and metadata.

## Phase 3: RAG Implementation

- Implement text chunking.
- Generate embeddings.
- Configure vector database.
- Implement semantic retrieval.

## Phase 4: Tabular Intelligence

- Implement query classification.
- Implement Pandas-based operations.
- Implement numerical calculations.
- Add source tracking.

## Phase 5: Hybrid Reasoning

- Combine text and tabular results.
- Generate evidence-backed responses.
- Implement follow-up questions.

## Phase 6: Hallucination Verification

- Validate evidence.
- Verify calculations.
- Implement abstention.
- Detect conflicting information.
- Generate citation references.

## Phase 7: Frontend Integration

- Connect upload interface.
- Connect chat interface.
- Display citations.
- Display calculation details.
- Display verification status.

## Phase 8: Testing and Deployment

- Test all supported file formats.
- Test numerical accuracy.
- Test missing evidence.
- Test conflicting documents.
- Test unsupported questions.
- Deploy frontend and backend.

---

# 12. ACCEPTANCE CRITERIA

The MVP will be considered complete when:

1. Users can upload PDF, XLSX and CSV documents.
2. The backend successfully extracts supported document content.
3. Users can ask natural-language questions.
4. Text-based questions retrieve relevant document passages.
5. Numerical questions use deterministic calculations where applicable.
6. Hybrid questions can combine textual and numerical evidence.
7. Answers display traceable source references.
8. Unsupported questions trigger an insufficient-evidence response.
9. Conflicting information is identified and communicated.
10. The interface displays the actual verification status.
11. Errors are handled without returning fabricated results.
12. The application can successfully demonstrate the complete workflow.

---

# 13. HACKATHON DEMONSTRATION SCENARIO

Prepare two sample files:

1. A sample financial report in PDF format.
2. A matching financial spreadsheet in Excel format.

Demonstrate these questions:

### Scenario 1: Numerical Question

User: "What was the total revenue in 2025?"

Expected system behaviour:
- Retrieve relevant numerical records.
- Calculate or retrieve the correct value.
- Display the answer.
- Show the source worksheet and cell/row references.

### Scenario 2: Textual Question

User: "What does the report mention about the company's revenue growth?"

Expected system behaviour:
- Retrieve the relevant paragraph.
- Generate a concise explanation.
- Cite the source page and section.

### Scenario 3: Hybrid Question

User: "Compare the revenue between 2024 and 2025 and explain the change using the report."

Expected system behaviour:
- Retrieve both years' values.
- Calculate the difference and percentage change.
- Retrieve the explanation from the PDF.
- Present both numerical and textual evidence.

### Scenario 4: Unsupported Question

User: "What was the company's revenue in 2028?"

Assume the uploaded documents do not contain this information.

Expected system behaviour:

"I could not find sufficient supporting information in the uploaded documents to answer this question."

### Scenario 5: Conflicting Information

Provide two sample documents containing different values for the same financial metric.

Expected system behaviour:
- Identify both values.
- Cite both sources.
- Highlight the discrepancy.
- Avoid silently choosing one value.

---

# 14. FINAL PROJECT VISION

TrustQuery AI aims to make document-based AI question answering more reliable and transparent.

Its core philosophy is:

"Don't just give an answer. Show the evidence, verify the numbers and admit when you don't know."

The project should demonstrate that combining RAG, structured data processing, deterministic calculations and evidence verification can produce a more trustworthy document intelligence system.

**END OF SPECIFICATION**