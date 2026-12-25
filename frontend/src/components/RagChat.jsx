import { useState } from 'react'
import { ArrowUpRight, MessageSquareText, Search, Sparkles } from 'lucide-react'
import { askQuestion, verifyAnswer } from '../services/api.js'
import VerificationSummary from './VerificationSummary.jsx'

export default function RagChat({ onQuestionAsked }) {
  const [question, setQuestion] = useState('')
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [verification, setVerification] = useState(null)
  const [verificationError, setVerificationError] = useState('')
  const [loading, setLoading] = useState(false)

  const submit = async (event) => {
    event.preventDefault()
    if (!question.trim() || loading) return
    setLoading(true)
    setError(null)
    setVerification(null)
    setVerificationError('')
    setResult(null)
    try {
      const askedQuestion = question.trim()
      const answer = await askQuestion(askedQuestion)
      setResult(answer)
      onQuestionAsked?.(askedQuestion)
      try {
        const evidence = answer.evidence.map((item) => ({ ...item, document_type: 'pdf' }))
        const documentIds = [...new Set(evidence.map((item) => item.document_id))]
        setVerification(await verifyAnswer(askedQuestion, answer.answer, evidence, documentIds))
      } catch (verificationFailure) {
        setVerificationError(verificationFailure.message)
      }
    } catch (requestError) {
      setError({ kind: requestError.kind || 'backend', message: requestError.message || 'Could not answer this question.' })
    } finally {
      setLoading(false)
    }
  }

  return (
    <section className="panel flex min-h-[540px] flex-col">
      <div className="panel-heading">
        <div className="flex items-center gap-3"><span className="heading-icon blue"><MessageSquareText size={18} /></span><div><h2 className="font-semibold">Ask your documents</h2><p className="mt-0.5 text-xs text-slate-500">Answers are grounded in indexed PDF passages</p></div></div>
        <span className="icon-button" aria-hidden="true"><Search size={17} /></span>
      </div>
      <div className="flex-1 overflow-y-auto px-5 py-5">
        {!result && !error && <div className="flex min-h-[300px] flex-col items-center justify-center text-center"><div className="chat-orb"><Sparkles size={22} /></div><h3 className="mt-5 text-lg font-semibold">Ask a question about an indexed PDF</h3><p className="mt-2 max-w-sm text-sm leading-6 text-slate-500">Index a PDF from Your documents, then ask about its contents. Answers include page evidence.</p><div className="mt-6 flex flex-wrap justify-center gap-2">{['What is the reported revenue?', 'Summarize the key risks'].map((suggestion) => <button type="button" key={suggestion} onClick={() => setQuestion(suggestion)} className="suggestion-chip">{suggestion}<ArrowUpRight size={13} /></button>)}</div></div>}
        {loading && <div className="rounded-lg bg-blue-50 px-4 py-3 text-sm text-blue-700" role="status">Retrieving evidence and preparing an answer…</div>}
        {error && <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800" role="alert"><p className="font-semibold">{error.kind === 'provider' ? 'Gemini provider error' : error.kind === 'validation' ? 'Answer citation validation error' : error.kind === 'connection' ? 'Backend connection error' : error.kind === 'response' ? 'Unexpected backend response' : 'Backend request error'}</p><p className="mt-1 leading-5">{error.message}</p></div>}
        {result && <div className="space-y-5">
          <section className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5"><h3 className="text-[10px] font-semibold uppercase tracking-wider text-slate-500">Your question</h3><p className="mt-1 text-sm leading-5 text-slate-700">{result.question}</p></section>
          <div className={`rounded-full px-2 py-1 text-[10px] font-semibold inline-block ${result.answer.startsWith('Insufficient evidence') || result.evidence.length === 0 ? 'bg-amber-100 text-amber-900' : 'bg-blue-100 text-blue-800'}`}>{result.answer.startsWith('Insufficient evidence') || result.evidence.length === 0 ? 'Insufficient document evidence' : 'Answer with retrieved evidence'}</div>
          <section><h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">Answer</h3><p className={`whitespace-pre-wrap rounded-lg p-4 text-sm leading-6 ${result.answer.startsWith('Insufficient evidence') ? 'bg-amber-50 text-amber-900' : 'bg-blue-50 text-slate-800'}`}>{result.answer}</p></section>
          <section><h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">Retrieved evidence ({result.evidence.length})</h3>{result.evidence.length ? <div className="space-y-2">{result.evidence.map((item) => <article key={item.chunk_id} className="rounded-lg border border-slate-200 p-3"><div className="mb-2 flex items-center justify-between gap-2"><p className="truncate text-xs font-semibold text-slate-700">{item.filename} <span className="font-normal text-slate-500">· PDF page {item.page_number}</span></p><span className="shrink-0 text-[10px] text-slate-400">Similarity score: {item.similarity.toFixed(4)}</span></div><p className="whitespace-pre-wrap text-xs leading-5 text-slate-600">{item.text}</p></article>)}</div> : <p className="text-xs text-slate-500">No relevant indexed passages were found.</p>}</section>
          <section><h3 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500">Citations ({result.citations.length})</h3>{result.citations.length ? <ul className="space-y-1.5">{result.citations.map((item) => <li key={`citation-${item.chunk_id}`} className="rounded-md border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700">{item.filename} <span className="font-normal text-slate-500">| PDF page {item.page_number}</span></li>)}</ul> : <p className="text-xs text-slate-500">No citations were returned for this answer.</p>}</section>
          <VerificationSummary result={verification} error={verificationError} />
        </div>}
      </div>
      <form className="border-t border-slate-100 p-4" onSubmit={submit}><label className="sr-only" htmlFor="rag-question">Question about indexed PDFs</label><div className="chat-input"><input id="rag-question" value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={2000} placeholder="Ask a question about indexed PDFs…" className="min-w-0 flex-1 bg-transparent text-sm text-slate-800 outline-none placeholder:text-slate-400" /><button type="submit" disabled={loading || question.trim().length < 2} className="send-button enabled:bg-blue-600 disabled:cursor-not-allowed" aria-label="Ask question"><ArrowUpRight size={17} /></button></div><p className="mt-2 text-center text-[11px] text-slate-400">Answers use retrieved evidence and show the supporting PDF pages.</p></form>
    </section>
  )
}
