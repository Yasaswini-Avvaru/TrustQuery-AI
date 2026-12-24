import { useEffect, useState } from 'react'
import { ArrowUpRight, GitCompareArrows, RotateCcw } from 'lucide-react'
import { askHybrid, verifyAnswer } from '../services/api.js'
import VerificationSummary from './VerificationSummary.jsx'

function verificationEvidence(result, question) {
  const records = result.pdf_evidence.map((item) => ({ ...item, document_type: 'pdf' }))
  const period = question.match(/\b(?:19|20)\d{2}\b/)?.[0]
  for (const calculation of result.tabular_evidence) {
    const rows = Array.isArray(calculation.result)
      ? calculation.result.filter((row) => row && typeof row.value === 'number').map((row) => ({ value: row.value, group: row.group }))
      : typeof calculation.result === 'number' ? [{ value: calculation.result }] : []
    for (const row of rows) records.push({
      document_id: calculation.document_id,
      filename: calculation.document_name,
      document_type: 'calculation',
      text: `${calculation.formula}${row.group !== undefined ? ` for ${row.group}` : ''} = ${row.value}. ${calculation.explanation}`,
      metric: calculation.formula.replace(/^(SUM|AVERAGE|COUNT|MIN|MAX)\(|\)$/g, ''),
      period,
      unit: calculation.formula.match(/\b(?:USD|EUR|GBP|CAD|AUD|JPY)\b|%/i)?.[0],
      value: row.value,
      source_references: calculation.source_references,
    })
  }
  return records
}

function evidenceLabel(item) {
  if (item.document_type === 'pdf') return `${item.filename}, page ${item.page_number}`
  if (item.document_type === 'xlsx') return `${item.filename}, worksheet ${item.worksheet}${Object.keys(item.cells || {}).length ? `, cells ${Object.keys(item.cells).join(', ')}` : ''}`
  if (item.document_type === 'csv') return `${item.filename}, row ${item.row_number}${item.column_names?.length ? `, columns ${item.column_names.join(', ')}` : ''}`
  return item.source_references?.map((ref) => `${ref.filename}${ref.worksheet ? `, worksheet ${ref.worksheet}` : ''}${ref.row_number ? `, row ${ref.row_number}` : ''}${Object.keys(ref.cells || {}).length ? `, cells ${Object.keys(ref.cells).join(', ')}` : ''}`).join('; ') || item.filename
}

export default function HybridAsk({ documents = [], onQuestionAsked }) {
  const [selected, setSelected] = useState([])
  const [question, setQuestion] = useState('')
  const [turns, setTurns] = useState([])
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const [verifyError, setVerifyError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => setSelected((current) => current.filter((id) => documents.some((document) => document.id === id))), [documents])
  const toggle = (id) => setSelected((current) => current.includes(id) ? current.filter((value) => value !== id) : [...current, id])
  const submit = async (event) => {
    event.preventDefault()
    if (busy || selected.length === 0 || question.trim().length < 2) return
    setBusy(true); setError(''); setVerifyError(''); setResult(null)
    try {
      const askedQuestion = question.trim()
      const context = turns.slice(-4).map((turn) => `Question: ${turn.question}\nAnswer: ${turn.answer}`).join('\n')
      const answer = await askHybrid(askedQuestion, selected, context)
      onQuestionAsked?.(askedQuestion)
      setTurns((current) => [...current, { question: askedQuestion, answer: answer.answer }].slice(-8))
      if (answer.classification === 'clarification') {
        setResult(answer)
        return
      }
      try {
        const verification = await verifyAnswer(askedQuestion, answer.answer, verificationEvidence(answer, askedQuestion), selected)
        setResult({ ...answer, verification })
      } catch (reason) {
        setResult(answer)
        setVerifyError(reason.message)
      }
    } catch (reason) { setError(reason.message) } finally { setBusy(false) }
  }

  return <section className="panel mt-6">
    <div className="panel-heading"><div className="flex items-center gap-3"><span className="heading-icon blue"><GitCompareArrows size={18} /></span><div><h2 className="font-semibold">Unified document question</h2><p className="mt-0.5 text-xs text-slate-500">Ask about PDFs, spreadsheets, or compare evidence across both</p></div></div></div>
    <div className="grid gap-5 p-5 lg:grid-cols-[minmax(0,0.8fr)_minmax(0,1.2fr)]">
      <fieldset className="min-w-0"><legend className="mb-2 text-xs font-semibold text-slate-600">Select source documents</legend><div className="max-h-64 space-y-1 overflow-y-auto rounded-lg border border-slate-200 p-2">{documents.length ? documents.map((document) => <label key={document.id} className="flex cursor-pointer items-center gap-2 rounded px-2 py-2 text-xs hover:bg-slate-50"><input type="checkbox" checked={selected.includes(document.id)} onChange={() => toggle(document.id)} /><span className="min-w-0 flex-1 truncate">{document.name}</span><span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">{document.file_type.toUpperCase()}</span><span className={`rounded px-1.5 py-0.5 text-[10px] ${document.file_type === 'pdf' && document.rag_status !== 'Indexed' ? 'bg-amber-50 text-amber-700' : 'bg-emerald-50 text-emerald-700'}`}>{document.file_type === 'pdf' ? document.rag_status || 'Pending' : 'Available'}</span></label>) : <p className="px-2 py-3 text-xs text-slate-500">No uploaded documents yet.</p>}</div><p className="mt-2 text-[11px] text-slate-400">PDFs need indexing before retrieval. Select only the sources for this question.</p></fieldset>
      <div><form onSubmit={submit} className="space-y-3"><label htmlFor="hybrid-question" className="block text-xs font-semibold text-slate-600">Question</label><textarea id="hybrid-question" value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={2000} rows={3} placeholder="Compare the 2025 revenue target in the report with spreadsheet actuals" className="w-full resize-y rounded-lg border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-blue-400 focus:ring-2 focus:ring-blue-100" /><div className="flex flex-wrap items-center gap-2"><button type="submit" disabled={busy || selected.length === 0 || question.trim().length < 2} className="primary-button">{busy ? 'Reviewing sources…' : 'Ask selected sources'} <ArrowUpRight size={15} /></button>{turns.length > 0 && <button type="button" className="secondary-button" onClick={() => { setTurns([]); setResult(null) }}><RotateCcw size={14} /> Clear conversation</button>}</div></form>
        {error && <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">{error}</p>}
        {turns.length > 1 && <div className="space-y-2">{turns.slice(0, -1).slice(-3).map((turn, index) => <article key={`${turn.question}-${index}`} className="rounded-lg bg-slate-50 px-3 py-2"><p className="text-[10px] font-semibold text-slate-500">Earlier question</p><p className="mt-1 text-xs text-slate-700">{turn.question}</p><p className="mt-1 line-clamp-2 text-[11px] text-slate-500">{turn.answer}</p></article>)}</div>}
        {result && <div className="mt-4 space-y-3"><div className={`rounded-lg p-4 ${result.classification === 'clarification' || result.answer.startsWith('Insufficient evidence') ? 'bg-amber-50 text-amber-900' : 'bg-blue-50 text-slate-800'}`}><div className="mb-2 flex items-center gap-2"><span className="rounded-full bg-white/80 px-2 py-1 text-[10px] font-semibold uppercase tracking-wide">{result.classification}</span>{result.classification === 'clarification' && <span className="text-xs">Clarification needed</span>}</div><p className="whitespace-pre-wrap text-sm leading-6">{result.answer}</p></div>
          {!!result.pdf_evidence.length && <section><h3 className="mb-1.5 text-xs font-semibold text-slate-600">PDF evidence · reported</h3><div className="space-y-2">{result.pdf_evidence.map((item) => <article key={item.chunk_id} className="rounded-lg border border-slate-200 p-3"><p className="text-xs font-semibold text-slate-700">{item.filename} · page {item.page_number}</p><p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-slate-600">{item.text}</p></article>)}</div></section>}
          {!!result.tabular_evidence.length && <section><h3 className="mb-1.5 text-xs font-semibold text-slate-600">Tabular evidence · calculated</h3><div className="space-y-2">{result.tabular_evidence.map((item, index) => <article key={`${item.document_id}-${index}`} className="rounded-lg border border-slate-200 p-3"><p className="text-xs font-semibold text-slate-700">{item.document_name}{item.worksheet ? ` · ${item.worksheet}` : ''}</p><p className="mt-1 font-mono text-xs text-blue-700">{item.formula} = {typeof item.result === 'object' ? JSON.stringify(item.result) : item.result}</p><p className="mt-1 text-xs text-slate-500">{item.explanation}</p><div className="mt-2 space-y-1">{item.source_references.slice(0, 8).map((ref, row) => <p key={`${ref.row_number}-${row}`} className="text-[11px] text-slate-500">{ref.document_type.toUpperCase()}{ref.worksheet ? ` · ${ref.worksheet}` : ''}{ref.row_number ? ` · row ${ref.row_number}` : ''}{Object.keys(ref.cells || {}).length ? ` · ${Object.entries(ref.cells).map(([cell, column]) => `${column} ${cell}`).join(', ')}` : ''} · {ref.column_names.join(', ')}</p>)}</div></article>)}</div></section>}
          {!!result.limitations.length && <section className="rounded-lg bg-amber-50 px-3 py-2"><h3 className="text-xs font-semibold text-amber-800">Limitations / missing information</h3>{result.limitations.map((item) => <p key={item} className="mt-1 text-xs leading-5 text-amber-800">{item}</p>)}</section>}
          <VerificationSummary result={result.verification} error={verifyError} />
        </div>}
      </div>
    </div>
  </section>
}
