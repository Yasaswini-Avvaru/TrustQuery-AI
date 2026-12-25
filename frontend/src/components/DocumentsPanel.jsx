import { useEffect, useRef, useState } from 'react'
import { Check, FileSpreadsheet, FileText, FolderOpen, LockKeyhole, Plus, Sparkles, Trash2, UploadCloud, X } from 'lucide-react'
import { deleteDocument, getDocument, getDocuments, indexDocument, uploadDocuments } from '../services/api.js'

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function fileIcon(type) {
  return type === 'pdf'
    ? <span className="file-icon pdf"><FileText size={17} /></span>
    : <span className="file-icon sheet"><FileSpreadsheet size={17} /></span>
}

export default function DocumentsPanel({ documents: sharedDocuments, onDocumentsChange, onRefresh }) {
  const inputRef = useRef(null)
  const [documents, setDocuments] = useState([])
  const [selectedFiles, setSelectedFiles] = useState([])
  const [progress, setProgress] = useState(null)
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState(null)
  const [preview, setPreview] = useState(null)
  const [dragging, setDragging] = useState(false)
  const visibleDocuments = sharedDocuments ?? documents

  const refresh = async () => {
    const result = await getDocuments()
    setDocuments(result.documents)
    onDocumentsChange?.(result.documents)
    return result.documents
  }

  const patchDocument = (id, changes) => {
    setDocuments((current) => current.map((item) => item.id === id ? { ...item, ...changes } : item))
    onDocumentsChange?.((current) => current.map((item) => item.id === id ? { ...item, ...changes } : item))
  }

  useEffect(() => {
    refresh().catch(() => setNotice({ type: 'error', text: 'Could not load documents. Check the backend connection.' }))
  }, [])

  useEffect(() => {
    if (!preview) return undefined
    const closeOnEscape = (event) => { if (event.key === 'Escape') setPreview(null) }
    window.addEventListener('keydown', closeOnEscape)
    return () => window.removeEventListener('keydown', closeOnEscape)
  }, [preview])

  const addFiles = (incoming) => {
    const allowed = [...incoming].filter((file) => /\.(pdf|xlsx|csv)$/i.test(file.name))
    const rejected = [...incoming].length - allowed.length
    setSelectedFiles((current) => [...current, ...allowed])
    setNotice(rejected ? { type: 'error', text: `${rejected} unsupported file${rejected === 1 ? '' : 's'} ignored. Choose PDF, XLSX or CSV files.` } : null)
  }

  const submitFiles = async () => {
    if (!selectedFiles.length || busy) return
    setBusy(true)
    setProgress(0)
    setNotice({ type: 'info', text: 'Uploading and processing selected files…' })
    try {
      const result = await uploadDocuments(selectedFiles, setProgress)
      await refresh()
      const failures = result.results.filter((item) => !item.success)
      const successes = result.documents.length
      setSelectedFiles([])
      if (inputRef.current) inputRef.current.value = ''
      setNotice(failures.length
        ? { type: successes ? 'info' : 'error', text: [...result.results.filter((item) => !item.success).map((item) => `${item.filename}: ${item.error}`), ...(successes ? [`${successes} document${successes === 1 ? '' : 's'} processed successfully.`] : [])].join(' ') }
        : { type: 'success', text: `${successes} document${successes === 1 ? '' : 's'} uploaded and processed.` })
    } catch (error) {
      setNotice({ type: 'error', text: error.message })
    } finally {
      setBusy(false)
      setProgress(null)
    }
  }

  const openPreview = async (document) => {
    setPreview({ loading: true, document })
    try {
      const result = await getDocument(document.id)
      setPreview({ loading: false, ...result })
    } catch (error) {
      setPreview({ loading: false, error: error.message, document })
    }
  }

  const removeDocument = async (document) => {
    try {
      await deleteDocument(document.id)
      setDocuments((current) => current.filter((item) => item.id !== document.id))
      onDocumentsChange?.((current) => current.filter((item) => item.id !== document.id))
      if (preview?.document?.id === document.id) setPreview(null)
      setNotice({ type: 'success', text: `${document.name} was deleted.` })
    } catch (error) {
      setNotice({ type: 'error', text: error.message })
    }
  }

  const startIndex = async (document) => {
    patchDocument(document.id, { rag_status: 'Processing' })
    try {
      const result = await indexDocument(document.id)
      patchDocument(document.id, { rag_status: result.status })
      setNotice({ type: 'success', text: `${document.name} indexed into ${result.chunk_count} PDF passage${result.chunk_count === 1 ? '' : 's'}${result.reused ? ' (existing embeddings reused).' : '.'}` })
    } catch (error) {
      try {
        const latestDocuments = await refresh()
        const latest = latestDocuments.find((item) => item.id === document.id)
        if (latest?.rag_status === 'Indexed') {
          setNotice({ type: 'success', text: `${document.name} is indexed. The request connection ended before its response arrived, but the backend confirms completion.` })
          return
        }
        if (error.kind === 'network' && latest?.rag_status === 'Processing') {
          // A synchronous indexing request may continue after the browser loses
          // its connection. Processing is not proof that it is still running or
          // that it completed, so require an explicit status refresh.
          patchDocument(document.id, { rag_status: 'Unknown' })
          setNotice({ type: 'error', text: `${error.message} The backend last reported Processing, but completion is unconfirmed. Wait for the service to recover, then use Refresh before retrying.` })
          return
        }
        const statusText = latest?.rag_status
          ? ` Backend status is ${latest.rag_status}; indexing is not being reported as successful.`
          : ' The backend did not return this document in its status refresh.'
        const kindText = error.kind === 'network'
          ? error.message
          : error.kind === 'backend'
            ? `The backend returned HTTP ${error.status || 'error'} during indexing: ${error.message}`
            : error.kind === 'response'
              ? error.message
              : `Indexing was rejected (HTTP ${error.status || 'error'}): ${error.message}`
        setNotice({ type: 'error', text: `${kindText}${statusText}` })
      } catch (statusError) {
        patchDocument(document.id, { rag_status: 'Unknown' })
        setNotice({
          type: 'error',
          text: `${error.message} The backend status could not be refreshed (${statusError.message}); the indexing result is unconfirmed.`,
        })
      }
    }
  }

  return (
    <section className="panel flex min-h-[540px] flex-col">
      <div className="panel-heading">
        <div className="flex items-center gap-3"><span className="heading-icon violet"><FolderOpen size={18} /></span><div><h2 className="font-semibold">Your documents</h2><p className="mt-0.5 text-xs text-slate-500">PDF reports and structured data</p></div></div>
        <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs text-slate-500">{visibleDocuments.length} {visibleDocuments.length === 1 ? 'document' : 'documents'}</span>
      </div>
      <div className="flex flex-1 flex-col gap-4 p-5">
        <div
          className={`upload-zone px-4 transition ${dragging ? 'border-blue-400 bg-blue-50' : ''}`}
          onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => { event.preventDefault(); setDragging(false); addFiles(event.dataTransfer.files) }}
        >
          <input ref={inputRef} className="sr-only" type="file" accept=".pdf,.xlsx,.csv,application/pdf,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" multiple onChange={(event) => addFiles(event.target.files)} />
          <div className="upload-icon"><UploadCloud size={21} /></div>
          <h3 className="mt-3 text-sm font-semibold">Drop documents here</h3>
          <p className="mt-1 max-w-[260px] text-xs leading-5 text-slate-500">Upload PDF reports, Excel workbooks, or CSV files.</p>
          <button type="button" className="secondary-button mt-3" onClick={() => inputRef.current?.click()}><Plus size={15} /> Browse files</button>
          <span className="mt-2 text-[11px] text-slate-400">PDF, XLSX or CSV · Up to 25 MB per file</span>
        </div>

        {!!selectedFiles.length && <div className="space-y-2" aria-live="polite">
          {selectedFiles.map((file, index) => <div key={`${file.name}-${file.lastModified}-${index}`} className="flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-xs">
            {fileIcon(file.name.split('.').pop().toLowerCase())}<span className="min-w-0 flex-1 truncate font-medium">{file.name}</span><span className="text-slate-400">{formatBytes(file.size)}</span>
            <button type="button" disabled={busy} onClick={() => setSelectedFiles((current) => current.filter((_, itemIndex) => itemIndex !== index))} className="rounded p-1 text-slate-400 hover:bg-slate-100" aria-label={`Remove ${file.name} from selection`}><X size={15} /></button>
          </div>)}
          {busy && <div className="h-1.5 overflow-hidden rounded-full bg-slate-100"><div className="h-full rounded-full bg-blue-600 transition-all" style={{ width: `${progress ?? 10}%` }} /></div>}
          <button type="button" className="primary-button w-full" disabled={busy} onClick={submitFiles}>{busy ? `Uploading… ${progress ?? 0}%` : `Upload ${selectedFiles.length} file${selectedFiles.length === 1 ? '' : 's'}`}</button>
        </div>}

        {notice && <div role="status" className={`rounded-lg px-3 py-2 text-xs leading-5 ${notice.type === 'error' ? 'bg-rose-50 text-rose-700' : notice.type === 'success' ? 'bg-emerald-50 text-emerald-700' : 'bg-blue-50 text-blue-700'}`}>{notice.text}</div>}

        <div className="min-h-0 flex-1">
          <div className="mb-2 flex items-center justify-between"><h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Workspace sources</h3><button type="button" onClick={() => (onRefresh ? onRefresh() : refresh()).catch((error) => setNotice({ type: 'error', text: error.message }))} className="text-xs font-medium text-blue-600 hover:text-blue-800">Refresh</button></div>
          {visibleDocuments.length === 0 ? <p className="rounded-lg bg-slate-50 px-3 py-4 text-center text-xs text-slate-500">No documents uploaded yet.</p> : <div className="max-h-48 space-y-1 overflow-y-auto">
            {visibleDocuments.map((document) => <div key={document.id} className="source-row group">
              {fileIcon(document.file_type)}
              <div className="min-w-0 flex-1"><button type="button" className="block max-w-full truncate text-left text-sm font-medium" onClick={() => openPreview(document)}>{document.name}</button><p className="text-xs text-slate-500">{formatBytes(document.size_bytes)} · {document.status}</p>{document.file_type === 'pdf' ? <span className={`mt-1 inline-flex rounded-full px-2 py-0.5 text-[10px] font-medium ${document.rag_status === 'Indexed' ? 'bg-emerald-50 text-emerald-700' : document.rag_status === 'Failed' ? 'bg-rose-50 text-rose-700' : document.rag_status === 'Processing' ? 'bg-blue-50 text-blue-700' : 'bg-slate-100 text-slate-600'}`}>{document.rag_status || 'Pending'}</span> : <p className="text-[10px] text-slate-400">RAG indexing is for PDFs</p>}</div>
              {document.file_type === 'pdf' && <button type="button" disabled={['Processing', 'Unknown'].includes(document.rag_status)} onClick={() => startIndex(document)} className="inline-flex shrink-0 items-center gap-1 rounded-md border border-blue-100 px-2 py-1.5 text-[11px] font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-50" aria-label={`${document.rag_status === 'Indexed' ? 'Re-index' : document.rag_status === 'Unknown' ? 'Refresh status before indexing' : 'Index'} ${document.name}`}><Sparkles size={13} />{document.rag_status === 'Indexed' ? 'Re-index' : document.rag_status === 'Unknown' ? 'Status unknown' : 'Index'}</button>}
              {document.status === 'completed' && <Check size={15} className="text-emerald-500" />}
              <button type="button" onClick={() => removeDocument(document)} className="rounded p-1 text-slate-400 opacity-70 hover:bg-rose-50 hover:text-rose-600" aria-label={`Delete ${document.name}`}><Trash2 size={15} /></button>
            </div>)}
          </div>}
        </div>

        <div className="mt-auto flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-2.5 text-[11px] leading-4 text-slate-500"><LockKeyhole size={14} className="shrink-0 text-slate-400" />Stored source paths are kept private.</div>
      </div>

      {preview && <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setPreview(null) }}>
        <section className="max-h-[85vh] w-full max-w-2xl overflow-hidden rounded-xl bg-white shadow-2xl" role="dialog" aria-modal="true" aria-label="Document preview">
          <header className="flex items-center justify-between border-b border-slate-100 px-5 py-4"><div className="min-w-0"><h2 className="truncate font-semibold">{preview.document?.name}</h2><p className="mt-1 text-xs text-slate-500">{preview.document?.file_type?.toUpperCase()} · {preview.document?.status}</p></div><button type="button" className="icon-button" onClick={() => setPreview(null)} aria-label="Close preview"><X size={18} /></button></header>
          <div className="max-h-[65vh] overflow-auto p-5">
            {preview.loading ? <p className="text-sm text-slate-500">Loading document…</p> : preview.error ? <p role="alert" className="text-sm text-rose-600">{preview.error}</p> : <>
              <div className="mb-3 flex flex-wrap gap-2 text-xs text-slate-500">
                {preview.document?.page_count && <span className="rounded bg-slate-100 px-2 py-1">{preview.document.page_count} pages</span>}
                {preview.document?.worksheet_count && <span className="rounded bg-slate-100 px-2 py-1">{preview.document.worksheet_count} worksheets</span>}
                {preview.document?.row_count && <span className="rounded bg-slate-100 px-2 py-1">{preview.document.row_count} rows</span>}
                <span className="rounded bg-emerald-50 px-2 py-1 text-emerald-700">{preview.document?.status}</span>
              </div>
              <pre className="whitespace-pre-wrap break-words rounded-lg bg-slate-50 p-4 font-mono text-xs leading-5 text-slate-700">{preview.document?.preview || 'No text preview available.'}</pre>
              {preview.extracted_content?.pages && <div className="mt-4 space-y-3">{preview.extracted_content.pages.map((page) => <section key={page.page_number}><h3 className="mb-1 text-xs font-semibold text-slate-700">Page {page.page_number}</h3><p className="whitespace-pre-wrap text-xs leading-5 text-slate-600">{page.text || 'No text extracted from this page.'}</p></section>)}</div>}
              {preview.extracted_content?.worksheets && <div className="mt-4 space-y-4">{preview.extracted_content.worksheets.map((sheet) => <section key={sheet.name}><h3 className="mb-1 text-xs font-semibold text-slate-700">{sheet.name} · {sheet.row_count} rows</h3><p className="text-xs text-slate-500">Columns: {sheet.columns.join(', ') || 'None'}</p><pre className="mt-2 whitespace-pre-wrap text-xs text-slate-600">{sheet.rows.slice(0, 20).map((row) => `${row.row_number}: ${JSON.stringify(row.values)}`).join('\n')}</pre></section>)}</div>}
              {preview.extracted_content?.rows && <pre className="mt-4 whitespace-pre-wrap text-xs leading-5 text-slate-600">{preview.extracted_content.rows.slice(0, 50).map((row) => `Row ${row.row_number}: ${JSON.stringify(row.values)}`).join('\n')}</pre>}
            </>}
          </div>
        </section>
      </div>}
    </section>
  )
}
