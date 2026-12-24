import { useCallback, useEffect, useMemo, useState } from 'react'
import { Activity, ArrowRight, BarChart3, CheckCircle2, Clock3, FileSpreadsheet, FileText, LayoutDashboard, MessageSquareText, ShieldCheck, Sparkles } from 'lucide-react'
import { checkApiHealth, getDocuments } from './services/api.js'
import DocumentsPanel from './components/DocumentsPanel.jsx'
import RagChat from './components/RagChat.jsx'
import TabularAnalysis from './components/TabularAnalysis.jsx'
import HybridAsk from './components/HybridAsk.jsx'

const navigation = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'documents', label: 'Documents', icon: FileText },
  { id: 'assistant', label: 'AI assistant', icon: MessageSquareText },
  { id: 'analysis', label: 'Data analysis', icon: BarChart3 },
  { id: 'pdf-search', label: 'PDF search', icon: Sparkles },
]

function SidebarLinks({ mobile = false }) {
  return navigation.map(({ id, label, icon: Icon }) => (
    <a key={id} href={`#${id}`} className={mobile ? 'nav-mobile-link' : 'nav-link'}>
      <Icon size={17} aria-hidden="true" /><span>{label}</span>
    </a>
  ))
}

function formatDate(value) {
  if (!value) return 'Recently added'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Recently added' : new Intl.DateTimeFormat(undefined, { month: 'short', day: 'numeric' }).format(date)
}

function formatBytes(bytes = 0) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function App() {
  const [apiState, setApiState] = useState('checking')
  const [documents, setDocuments] = useState([])
  const [documentsError, setDocumentsError] = useState('')
  const [recentQuestions, setRecentQuestions] = useState([])

  const refreshDocuments = useCallback(async () => {
    try {
      const result = await getDocuments()
      setDocuments(result.documents)
      setDocumentsError('')
      return result.documents
    } catch (error) {
      setDocumentsError(error.message || 'Could not load documents.')
      throw error
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    checkApiHealth({ signal: controller.signal })
      .then((data) => setApiState(data.status === 'ok' ? 'connected' : 'unavailable'))
      .catch((error) => { if (error.name !== 'AbortError') setApiState('unavailable') })
    refreshDocuments().catch(() => {})
    return () => controller.abort()
  }, [refreshDocuments])

  const counts = useMemo(() => ({
    total: documents.length,
    indexed: documents.filter((document) => document.file_type === 'pdf' && document.rag_status === 'Indexed').length,
    tables: documents.filter((document) => ['xlsx', 'csv'].includes(document.file_type)).length,
    processing: documents.filter((document) => document.status === 'processing' || document.rag_status === 'Processing').length,
  }), [documents])

  const recordQuestion = (question) => {
    setRecentQuestions((current) => [question, ...current.filter((item) => item.toLowerCase() !== question.toLowerCase())].slice(0, 5))
  }

  return <div className="min-h-screen bg-[#f5f7fb] text-slate-900">
    <aside className="app-sidebar" aria-label="Main navigation">
      <a className="flex items-center gap-3 px-2 py-2" href="#overview" aria-label="TrustQuery AI overview">
        <span className="brand-mark"><ShieldCheck size={20} strokeWidth={2.2} /></span>
        <span className="text-base font-bold tracking-tight">TrustQuery<span className="text-blue-600"> AI</span></span>
      </a>
      <div className="sidebar-workspace"><span className="workspace-avatar">T</span><span className="min-w-0 flex-1"><strong>TrustQuery workspace</strong><small>Local project</small></span><span className="workspace-menu" aria-hidden="true">···</span></div>
      <p className="nav-caption">WORKSPACE</p>
      <nav className="flex flex-col gap-1"><SidebarLinks /></nav>
      <div className="sidebar-bottom"><div className={`connection-card ${apiState}`}><span className="status-dot" /><span><strong>{apiState === 'connected' ? 'Backend connected' : apiState === 'checking' ? 'Connecting to API' : 'Backend disconnected'}</strong><small>{apiState === 'connected' ? 'All systems operational' : apiState === 'checking' ? 'Checking local service' : 'Check that FastAPI is running'}</small></span></div><p className="sidebar-version">TrustQuery AI · Document intelligence</p></div>
    </aside>

    <div className="app-main">
      <header className="app-topbar"><div className="mobile-brand"><span className="brand-mark"><ShieldCheck size={19} /></span><span>TrustQuery<span className="text-blue-600"> AI</span></span></div><nav className="mobile-nav" aria-label="Mobile navigation"><SidebarLinks mobile /></nav><div className="topbar-right"><span className={`connection-pill ${apiState}`} role="status" aria-live="polite"><span className="status-dot" />{apiState === 'connected' ? 'Connected' : apiState === 'checking' ? 'Connecting' : 'Disconnected'}</span><span className="avatar" aria-label="TrustQuery workspace">T</span></div></header>

      <main className="app-content">
        <section id="overview" className="dashboard-hero scroll-mt-24"><div><div className="eyebrow"><Sparkles size={14} /> DOCUMENT INTELLIGENCE WORKSPACE</div><h1>Good morning, analyst</h1><p>Bring your financial reports and spreadsheets together. Ask a question, inspect its sources, and review what the evidence supports.</p></div><a href="#assistant" className="primary-button hero-action"><MessageSquareText size={16} /> Ask your documents <ArrowRight size={15} /></a></section>

        {documentsError && <div className="mb-5 flex items-center justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800" role="alert"><span>{documentsError}</span><button type="button" className="text-xs font-semibold underline" onClick={() => refreshDocuments().catch(() => {})}>Retry</button></div>}

        <section aria-label="Workspace overview" className="overview-grid">
          <article className="stat-card"><span className="stat-icon indigo"><FileText size={18} /></span><span className="stat-copy"><span>Uploaded documents</span><strong>{counts.total}</strong></span><span className="stat-foot">Across all file types</span></article>
          <article className="stat-card"><span className="stat-icon green"><FileSpreadsheet size={18} /></span><span className="stat-copy"><span>Spreadsheets ready</span><strong>{counts.tables}</strong></span><span className="stat-foot">CSV and Excel files</span></article>
          <article className="stat-card"><span className="stat-icon blue"><Sparkles size={18} /></span><span className="stat-copy"><span>PDFs indexed</span><strong>{counts.indexed}</strong></span><span className="stat-foot">Available for retrieval</span></article>
          <article className="stat-card"><span className="stat-icon amber"><Activity size={18} /></span><span className="stat-copy"><span>Processing</span><strong>{counts.processing}</strong></span><span className="stat-foot">Current document tasks</span></article>
        </section>

        <section className="overview-lower">
          <article className="panel recent-panel"><div className="panel-heading"><div><h2 className="font-semibold">Recent documents</h2><p className="mt-1 text-xs text-slate-500">Latest files in this workspace</p></div><a href="#documents" className="text-xs font-semibold text-blue-700 hover:text-blue-900">Manage documents <ArrowRight size={13} className="ml-1 inline" /></a></div>
            {documents.slice(0, 5).length ? <div className="recent-list">{documents.slice(0, 5).map((document) => <a key={document.id} href="#documents" className="recent-document"><span className={`recent-file-mark ${document.file_type}`}>{document.file_type === 'pdf' ? <FileText size={16} /> : <FileSpreadsheet size={16} />}</span><span className="min-w-0 flex-1"><strong>{document.name}</strong><small>{document.file_type.toUpperCase()} · {formatBytes(document.size_bytes)} · {formatDate(document.uploaded_at)}</small></span><span className={`status-label ${document.status === 'completed' ? 'complete' : 'pending'}`}>{document.status || 'Pending'}</span></a>)}</div> : <div className="empty-state compact"><span><FileText size={19} /></span><p>No documents yet</p><small>Upload your first report or spreadsheet to begin.</small><a href="#documents" className="text-xs font-semibold text-blue-700">Add documents <ArrowRight size={13} className="ml-1 inline" /></a></div>}
          </article>
          <article className="panel recent-panel"><div className="panel-heading"><div><h2 className="font-semibold">Recent questions</h2><p className="mt-1 text-xs text-slate-500">Asked in this session</p></div><span className="heading-icon blue"><Clock3 size={17} /></span></div>
            {recentQuestions.length ? <div className="recent-list">{recentQuestions.map((question, index) => <a href="#assistant" key={`${question}-${index}`} className="recent-question"><span className="question-number">0{index + 1}</span><span>{question}</span><ArrowRight size={14} /></a>)}</div> : <div className="empty-state compact"><span><MessageSquareText size={19} /></span><p>No questions asked yet</p><small>Your questions from this session will appear here.</small><a href="#assistant" className="text-xs font-semibold text-blue-700">Start a conversation <ArrowRight size={13} className="ml-1 inline" /></a></div>}
          </article>
        </section>

        <section className="quick-access" aria-label="Quick access"><a href="#assistant"><span className="quick-icon blue"><MessageSquareText size={17} /></span><span><strong>Ask across documents</strong><small>Use PDFs, Excel and CSV sources</small></span><ArrowRight size={15} /></a><a href="#analysis"><span className="quick-icon green"><BarChart3 size={17} /></span><span><strong>Analyze a spreadsheet</strong><small>Run deterministic calculations</small></span><ArrowRight size={15} /></a><a href="#documents"><span className="quick-icon violet"><FileSpreadsheet size={17} /></span><span><strong>Manage your library</strong><small>Upload, preview or remove files</small></span><ArrowRight size={15} /></a></section>

        <section id="assistant" className="content-section scroll-mt-24"><div className="section-heading"><div><p className="section-kicker">ASK & VERIFY</p><h2>Document assistant</h2><p>Ask a question, inspect source evidence, and see the verification result.</p></div><span className="section-count"><CheckCircle2 size={14} /> Evidence linked</span></div><HybridAsk documents={documents} onQuestionAsked={recordQuestion} /></section>

        <section id="documents" className="content-section scroll-mt-24"><div className="section-heading"><div><p className="section-kicker">YOUR LIBRARY</p><h2>Documents</h2><p>Upload reports and spreadsheets, preview extracted content, and index PDFs for retrieval.</p></div></div><DocumentsPanel documents={documents} onDocumentsChange={setDocuments} onRefresh={refreshDocuments} /></section>

        <section id="analysis" className="content-section scroll-mt-24"><div className="section-heading"><div><p className="section-kicker">STRUCTURED DATA</p><h2>Spreadsheet analysis</h2><p>Calculate totals, averages, group results, and filtered values from tabular sources.</p></div></div><TabularAnalysis documents={documents} onQuestionAsked={recordQuestion} /></section>

        <section id="pdf-search" className="content-section scroll-mt-24"><div className="section-heading"><div><p className="section-kicker">PDF RETRIEVAL</p><h2>Search indexed reports</h2><p>Ask a PDF-focused question and inspect the retrieved passages.</p></div></div><RagChat onQuestionAsked={recordQuestion} /></section>
        <footer className="app-footer"><span>TrustQuery AI</span><span>Answers stay connected to their document evidence.</span><a href="#overview">Back to top ↑</a></footer>
      </main>
    </div>
  </div>
}

export default App
