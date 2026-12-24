function sourceLabel(item) {
  if (item.document_type === 'pdf') return `${item.filename} · page ${item.page_number}`
  if (item.document_type === 'xlsx') return `${item.filename} · worksheet ${item.worksheet}${Object.keys(item.cells || {}).length ? ` · cells ${Object.keys(item.cells).join(', ')}` : ''}`
  if (item.document_type === 'csv') return `${item.filename} · row ${item.row_number}${item.column_names?.length ? ` · columns ${item.column_names.join(', ')}` : ''}`
  const references = item.source_references || []
  if (!references.length) return `${item.filename} · calculated evidence`
  return references.map((ref) => `${ref.filename || item.filename}${ref.worksheet ? ` · worksheet ${ref.worksheet}` : ''}${ref.row_number ? ` · row ${ref.row_number}` : ''}${Object.keys(ref.cells || {}).length ? ` · cells ${Object.keys(ref.cells).join(', ')}` : ''}`).join('; ')
}

export default function VerificationSummary({ result, error }) {
  if (error) return <p role="alert" className="mt-3 rounded-lg bg-rose-50 px-3 py-2 text-xs leading-5 text-rose-700">Answer was returned, but verification failed: {error}</p>
  if (!result) return null
  return <section className="mt-4 space-y-3 rounded-lg border border-slate-200 p-3" aria-label="Evidence verification">
    <div><h3 className="text-xs font-semibold text-slate-700">Evidence verification: {result.overall_status.replaceAll('_', ' ')}</h3><p className="mt-1 text-xs text-slate-500">{result.explanation}</p></div>
    <details className="rounded-lg bg-slate-50 p-3"><summary className="cursor-pointer text-[10px] font-semibold uppercase tracking-wide text-slate-600">Original answer</summary><p className="mt-2 whitespace-pre-wrap text-xs leading-5 text-slate-700">{result.original_answer}</p></details>
    <div className="rounded-lg bg-blue-50 p-3"><p className="text-[10px] font-semibold uppercase tracking-wide text-blue-700">Suggested corrected answer</p><p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-slate-800">{result.suggested_corrected_answer}</p></div>
    <div className="space-y-2">{result.claims.map((claim, index) => <article key={`${claim.claim_text}-${index}`} className="rounded-lg border border-slate-200 p-3">
      <div className="flex flex-wrap items-center gap-2"><span className="text-xs font-medium text-slate-800">{claim.claim_text}</span><span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] font-semibold">{claim.status.replaceAll('_', ' ')}</span><span className="text-[10px] text-slate-500">{claim.claim_type} · {claim.claim_categories.join(', ')}{claim.citation_present ? ' · citation checked' : ''}</span></div>
      <p className="mt-1 text-xs leading-5 text-slate-500">{claim.explanation}</p>
      {!!claim.supporting_evidence.length && <div className="mt-2"><p className="text-[10px] font-semibold text-emerald-800">Supporting evidence</p>{claim.supporting_evidence.map((item, refIndex) => <p key={`support-${item.document_id}-${refIndex}`} className="mt-1 break-words text-[11px] text-slate-600">{sourceLabel(item)}{item.text ? ` — ${item.text}` : item.value !== null && item.value !== undefined ? ` — value ${item.value}` : ''}</p>)}</div>}
      {!!claim.contradicting_evidence.length && <div className="mt-2"><p className="text-[10px] font-semibold text-rose-800">Contradicting evidence</p>{claim.contradicting_evidence.map((item, refIndex) => <p key={`conflict-${item.document_id}-${refIndex}`} className="mt-1 break-words text-[11px] text-slate-600">{sourceLabel(item)}{item.text ? ` — ${item.text}` : item.value !== null && item.value !== undefined ? ` — value ${item.value}` : ''}</p>)}</div>}
    </article>)}</div>
    {!!result.contradictions.length && <div className="rounded-lg border border-amber-200 bg-amber-50 p-3"><p className="text-[10px] font-semibold text-amber-900">Unresolved contradictions</p>{result.contradictions.map((item) => <p key={item} className="mt-1 break-words text-xs leading-5 text-amber-900">{item}</p>)}</div>}
  </section>
}
