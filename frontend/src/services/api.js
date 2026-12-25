const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')

export async function checkApiHealth({ signal } = {}) {
  const response = await fetch(`${API_BASE_URL}/api/health`, { signal })
  if (!response.ok) {
    throw new Error(`Health check failed with HTTP ${response.status}`)
  }
  return response.json()
}

export async function getDocuments() {
  const response = await fetch(`${API_BASE_URL}/api/documents`)
  if (!response.ok) throw new Error('Could not load documents.')
  return response.json()
}

export async function getDocument(documentId) {
  const response = await fetch(`${API_BASE_URL}/api/documents/${encodeURIComponent(documentId)}`)
  if (!response.ok) throw new Error('Could not load this document.')
  return response.json()
}

export async function deleteDocument(documentId) {
  const response = await fetch(`${API_BASE_URL}/api/documents/${encodeURIComponent(documentId)}`, { method: 'DELETE' })
  if (!response.ok) throw new Error('Could not delete this document.')
  return response.json()
}

export async function indexDocument(documentId) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}/api/rag/index/${encodeURIComponent(documentId)}`, { method: 'POST' })
  } catch {
    const error = new Error('The indexing request received no response. This can be a network or CORS issue, a timeout, or a backend restart; check backend logs and refresh the document status before retrying.')
    error.kind = 'network'
    throw error
  }
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map((item) => item?.msg).filter(Boolean).join('; ')
      : payload.detail
    const error = new Error(detail || `The backend rejected indexing with HTTP ${response.status}.`)
    error.kind = response.status >= 500 ? 'backend' : 'indexing'
    error.status = response.status
    throw error
  }
  if (payload.status !== 'Indexed' || payload.document_id !== documentId || !Number.isInteger(payload.chunk_count)) {
    const error = new Error('The backend returned an unexpected indexing response. Refresh the document status before retrying.')
    error.kind = 'response'
    throw error
  }
  return payload
}

export async function askQuestion(question, topK = undefined) {
  let response
  try {
    response = await fetch(`${API_BASE_URL}/api/rag/ask`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ question, ...(topK ? { top_k: topK } : {}) }),
    })
  } catch {
    const error = new Error('Could not reach the backend. Check that FastAPI is running and try again.')
    error.kind = 'connection'
    throw error
  }

  const payload = await response.json().catch(() => ({}))
  if (!response.ok) {
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map((item) => item?.msg).filter(Boolean).join('; ')
      : payload.detail
    const message = detail || `The Ask request failed with HTTP ${response.status}.`
    const isAnswerValidationError = response.status === 502 && /answer|citation|source/i.test(message)
    const isProviderError = response.status === 503 && /Gemini|LLM provider|configured LLM provider/i.test(message)
    const error = new Error(message)
    error.kind = isAnswerValidationError ? 'validation' : isProviderError ? 'provider' : 'backend'
    error.status = response.status
    throw error
  }
  if (typeof payload.question !== 'string' || typeof payload.answer !== 'string' || !Array.isArray(payload.evidence) || !Array.isArray(payload.citations)) {
    const error = new Error('The backend returned an unexpected Ask response. Please try again.')
    error.kind = 'response'
    throw error
  }
  return payload
}

export async function getTabularSchema(documentId) {
  const response = await fetch(`${API_BASE_URL}/api/tabular/schema/${encodeURIComponent(documentId)}`)
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(payload.detail || 'Could not load table schema.')
  return payload
}

export async function analyzeTabularDocument(documentId) {
  const response = await fetch(`${API_BASE_URL}/api/tabular/analyze/${encodeURIComponent(documentId)}`, { method: 'POST' })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(payload.detail || 'Could not analyze this table.')
  return payload
}

export async function queryTabular(documentId, question, worksheet) {
  const response = await fetch(`${API_BASE_URL}/api/tabular/query`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ document_id: documentId, question, ...(worksheet ? { worksheet } : {}) }),
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(payload.detail || 'Could not calculate the requested result.')
  return payload
}

export async function askHybrid(question, documentIds, conversationContext) {
  const response = await fetch(`${API_BASE_URL}/api/hybrid/ask`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, document_ids: documentIds, ...(conversationContext ? { conversation_context: conversationContext } : {}) }),
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(payload.detail || 'Could not answer from the selected documents.')
  return payload
}

export async function verifyAnswer(question, generatedAnswer, evidence, documentIds) {
  const response = await fetch(`${API_BASE_URL}/api/verification/check`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, generated_answer: generatedAnswer, evidence, document_ids: documentIds }),
  })
  const payload = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(payload.detail || 'Could not verify this answer.')
  return payload
}

export function uploadDocuments(files, onProgress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest()
    const body = new FormData()
    for (const file of files) body.append('files', file)
    request.open('POST', `${API_BASE_URL}/api/documents/upload`)
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100))
    }
    request.onerror = () => reject(new Error('Could not reach the document service. Check that the backend is running.'))
    request.onload = () => {
      let payload
      try { payload = JSON.parse(request.responseText) } catch { reject(new Error('The document service returned an invalid response.')); return }
      if (request.status < 200 || request.status >= 300) {
        reject(new Error(payload.detail || 'Upload failed.'))
        return
      }
      resolve(payload)
    }
    request.send(body)
  })
}
