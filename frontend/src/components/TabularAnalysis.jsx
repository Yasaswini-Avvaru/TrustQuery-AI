import { useEffect, useState } from 'react'
import { Calculator, FileSpreadsheet } from 'lucide-react'
import { getTabularSchema, queryTabular, verifyAnswer } from '../services/api.js'
import VerificationSummary from './VerificationSummary.jsx'

export default function TabularAnalysis({ documents = [], onQuestionAsked }) {
  const tableDocuments = documents.filter((document) => ['xlsx', 'csv'].includes(document.file_type))
  const [documentId, setDocumentId] = useState('')
  const [schema, setSchema] = useState(null)
  const [worksheet, setWorksheet] = useState('')
  const [question, setQuestion] = useState('')
  const [answer, setAnswer] = useState(null)
  const [verification, setVerification] = useState(null)
  const [verificationError, setVerificationError] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!documentId) { setSchema(null); return }
    setSchema(null); setAnswer(null); setError('')
    getTabularSchema(documentId).then((value) => { setSchema(value); setWorksheet(value.datasets[0]?.worksheet || '') }).catch((reason) => setError(reason.message))
  }, [documentId])

  useEffect(() => {
    if (documentId && !tableDocuments.some((document) => document.id === documentId)) {
      setDocumentId('')
      setSchema(null)
      setAnswer(null)
      setVerification(null)
    }
  }, [documents, documentId])

  const submit = async (event) => {
    event.preventDefault()
    if (!documentId || !question.trim() || busy) return
    setBusy(true); setError(''); setAnswer(null); setVerification(null); setVerificationError('')
    try {
      const askedQuestion = question.trim()
      const result = await queryTabular(documentId, askedQuestion, worksheet)
      setAnswer(result)
      onQuestionAsked?.(askedQuestion)
      const resultRows = Array.isArray(result.result)
        ? result.result.filter((row) => row && typeof row.value === 'number').map((row) => ({ value: row.value, group: row.group }))
        : typeof result.result === 'number' ? [{ value: result.result }] : []
      const period = askedQuestion.match(/\b(?:19|20)\d{2}\b/)?.[0]
      const evidence = resultRows.map((row) => ({
        document_id: result.document_id,
        filename: result.document_name,
        document_type: 'calculation',
        text: `${result.formula}${row.group !== undefined ? ` for ${row.group}` : ''} = ${row.value}. ${result.explanation}`,
        metric: result.formula.match(/\(([^)]+)\)/)?.[1] || result.formula,
        period,
        unit: result.formula.match(/\b(?:USD|EUR|GBP|CAD|AUD|JPY)\b|%/i)?.[0],
        value: row.value,
        source_references: result.source_references.map((ref) => ({ filename: ref.document_name, worksheet: ref.worksheet, row_number: ref.row_number, column_names: ref.column_names, cells: ref.cells })),
      }))
      try { setVerification(await verifyAnswer(askedQuestion, `${result.formula} = ${JSON.stringify(result.result)}`, evidence, [result.document_id])) } catch (reason) { setVerificationError(reason.message) }
    } catch (reason) { setError(reason.message) } finally { setBusy(false) }
  }

  const selectedDataset = schema?.datasets.find((item) => (item.worksheet || '') === worksheet) || schema?.datasets[0]
  return <section className="panel mt-6">
    <div className="panel-heading"><div className="flex items-center gap-3"><span className="heading-icon violet"><Calculator size={18} /></span><div><h2 className="font-semibold">Spreadsheet analysis</h2><p className="mt-0.5 text-xs text-slate-500">Deterministic calculations from uploaded Excel and CSV data</p></div></div></div>
    <div className="grid gap-5 p-5 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
      <div className="space-y-4">
        <label className="block text-xs font-semibold text-slate-600">Dataset<select value={documentId} onChange={(event) => setDocumentId(event.target.value)} className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm"><option value="">Choose an Excel or CSV document</option>{tableDocuments.map((doc) => <option key={doc.id} value={doc.id}>{doc.name}</option>)}</select></label>
        {schema?.datasets.length > 1 && <label className="block text-xs font-semibold text-slate-600">Worksheet<select value={worksheet} onChange={(event) => { setWorksheet(event.target.value); setAnswer(null) }} className="mt-1.5 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm">{schema.datasets.map((item) => <option key={item.worksheet} value={item.worksheet}>{item.worksheet} · {item.row_count} rows</option>)}</select></label>}
        {selectedDataset && <div className="rounded-lg bg-slate-50 p-3"><div className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-600"><FileSpreadsheet size={14} />{selectedDataset.worksheet || 'CSV'} · {selectedDataset.row_count} rows</div><div className="flex flex-wrap gap-1.5">{selectedDataset.columns.map((column) => <span key={column.name} title={`${column.semantic_type}, ${column.data_type}`} className="rounded bg-white px-2 py-1 text-[11px] text-slate-600">{column.name}</span>)}</div></div>}
      </div>
      <div>
        <form onSubmit={submit} className="space-y-3"><label className="block text-xs font-semibold text-slate-600" htmlFor="tabular-question">Ask a calculation question</label><textarea id="tabular-question" value={question} onChange={(event) => setQuestion(event.target.value)} placeholder="For example: What is the total revenue by region?" rows={3} maxLength={2000} className="w-full resize-y rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100" /><button className="primary-button" type="submit" disabled={!documentId || !question.trim() || busy}>{busy ? 'Calculating…' : 'Calculate'}</button></form>
        {error && <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs leading-5 text-rose-700">{error}</p>}
        {answer && <div className="mt-4 space-y-3 rounded-lg border border-slate-200 p-4"><div><p className="text-xs font-medium text-slate-500">{answer.question}</p><p className="mt-1 text-xl font-semibold text-slate-900">{Array.isArray(answer.result) ? answer.result.map((row) => `${row.group}: ${row.value}`).join(' · ') : typeof answer.result === 'object' ? `${answer.result.group}: ${answer.result.value}` : answer.result}</p></div><div className="rounded bg-slate-50 px-3 py-2"><p className="font-mono text-xs text-slate-700">{answer.formula}</p><p className="mt-1 text-xs text-slate-500">{answer.explanation}</p></div><div><h3 className="mb-1 text-xs font-semibold text-slate-600">Sources</h3><div className="space-y-1 text-xs text-slate-500">{answer.source_references.slice(0, 8).map((ref, index) => <p key={`${ref.row_number}-${index}`}>{ref.document_name}{ref.worksheet ? ` · ${ref.worksheet}` : ''} · row {ref.row_number}{ref.cells && Object.keys(ref.cells).length ? ` · ${Object.entries(ref.cells).map(([cell, col]) => `${col} ${cell}`).join(', ')}` : ''} · {ref.column_names.join(', ')}</p>)}</div></div>{answer.assumptions.map((item) => <p key={item} className="text-[11px] text-amber-700">{item}</p>)}<VerificationSummary result={verification} error={verificationError} /></div>}
      </div>
    </div>
  </section>
}
