import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api/client'
import type { DocumentReceipt, PacketReview, ProjectPage, ReviewDecisionInput } from './api/client'

function message(error: unknown) {
  return error instanceof Error ? error.message : 'Could not finish the request.'
}

const findingLabels: Record<PacketReview['checks'][number]['kind'], string> = {
  dc_capacity: 'DC capacity',
  ul1741_certificate: 'UL 1741 certificate',
  utility_requirements: 'Utility requirements',
}

function ReviewResults({ review, saving, onDecision }: {
  review: PacketReview
  saving: boolean
  onDecision: (event: FormEvent<HTMLFormElement>) => void
}) {
  const evidence = useRef<HTMLDetailsElement>(null)
  return (
    <div className="review-results">
      <dl className="fact-grid">
        {[
          ['Module count', review.facts.module_count],
          ['Module rating (W)', review.facts.module_rating_w],
          ['Declared DC (kW)', review.facts.declared_dc_kw],
          ['Calculated DC (kW)', review.facts.calculated_dc_kw],
        ].map(([label, value]) => <div key={label}>
          <dt>{label}</dt><dd>{value ?? 'Unknown'}</dd>
        </div>)}
      </dl>
      <div className="finding-grid">
        <section aria-labelledby="findings-title">
          <h3 id="findings-title">Findings</h3>
          <ul className="finding-list">
            {review.checks.map((check) => <li key={check.kind}>
              <div className="finding-title">
                <strong>{findingLabels[check.kind]}</strong>
                <span className="outcome" data-outcome={check.outcome}>{check.outcome}</span>
              </div>
              <p>{check.message}</p>
              {check.source && <a className="text-action" href={check.source.url} target="_blank" rel="noreferrer">
                {check.source.document_version} · {check.source.page_or_section}
              </a>}
              {check.kind === 'dc_capacity' && review.facts.evidence.length > 0 && (
                <a className="text-action" href="#pdf-evidence" onClick={() => {
                  if (evidence.current) evidence.current.open = true
                }}>View PDF evidence</a>
              )}
            </li>)}
          </ul>
          {review.facts.evidence.length > 0 && <details ref={evidence} id="pdf-evidence" className="evidence">
            <summary>PDF evidence <span>{review.facts.evidence.length}</span></summary>
            <ul>
              {review.facts.evidence.map((item, index) => <li key={index}>
                <span className="page-reference">Page {item.page_number}</span><q>{item.excerpt}</q>
              </li>)}
            </ul>
          </details>}
        </section>

        <section className="decision-panel" aria-labelledby="decision-title">
          <h3 id="decision-title">Operator decision</h3>
          {review.decision ? (
            <div className="decision-record">
              <strong>{review.decision.outcome === 'acknowledged' ? 'Operator acknowledged' : 'Operator requested changes'}</strong>
              <p>{review.decision.note}</p>
              <time dateTime={review.decision.decided_at}>{new Date(review.decision.decided_at).toLocaleString()}</time>
            </div>
          ) : (
            <form onSubmit={onDecision} className="form-stack">
              <label htmlFor="decision-outcome">Decision</label>
              <select id="decision-outcome" name="outcome" defaultValue="" required>
                <option disabled value="">Select a decision</option>
                <option value="acknowledged">Acknowledge findings</option>
                <option value="needs_changes">Request changes</option>
              </select>
              <label htmlFor="decision-note">Decision note</label>
              <textarea id="decision-note" name="note" maxLength={4000} rows={3} required />
              <button className="primary" disabled={saving}>{saving ? 'Recording…' : 'Record decision'}</button>
            </form>
          )}
          <a className="secondary export-link" download={`wattready-review-${review.id}.json`}
            href={`data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(review, null, 2))}`}>
            Download report <span>JSON ↓</span>
          </a>
        </section>
      </div>
    </div>
  )
}

export function ReviewPanel({ projects, projectId, onProjectChange, uploaded }: {
  projects: ProjectPage['items']
  projectId: string
  onProjectChange: (projectId: string) => void
  uploaded: DocumentReceipt | null
}) {
  const [documents, setDocuments] = useState<DocumentReceipt[]>([])
  const [offset, setOffset] = useState(0)
  const [document, setDocument] = useState<DocumentReceipt | null>(null)
  const [review, setReview] = useState<PacketReview | null>(null)
  const [loading, setLoading] = useState(false)
  const [activity, setActivity] = useState<'loading' | 'running' | 'saving' | null>(null)
  const [error, setError] = useState('')

  const lastUpload = useRef<DocumentReceipt | null>(null)
  const activeMutation = useRef<AbortController | null>(null)

  const activeDocument = document?.project_id === projectId ? document : null
  const activeReview = review?.document_id === activeDocument?.id ? review : null

  useEffect(() => {
    setDocuments([])
    setDocument(null)
    setOffset(0)
  }, [projectId])

  useEffect(() => {
    if (uploaded && uploaded.project_id === projectId && uploaded !== lastUpload.current && !activity) {
      lastUpload.current = uploaded
      setOffset(0)
      setDocument(uploaded)
    }
  }, [uploaded, projectId, activity])

  useEffect(() => {
    if (!projectId) return
    let active = true
    setLoading(true)
    setError('')
    api.documents(projectId, offset).then(
      (items) => { if (active) setDocuments(items) },
      (failure) => { if (active) { setDocuments([]); setError(message(failure)) } },
    ).finally(() => { if (active) setLoading(false) })
    return () => { active = false }
  }, [projectId, offset, uploaded])

  useEffect(() => {
    setReview(null)
    if (!activeDocument) {
      setActivity(null)
      return
    }
    let active = true
    setActivity('loading')
    setError('')
    api.getReview(activeDocument).then(
      (result) => { if (active) setReview(result) },
      (failure) => {
        if (active && !(failure instanceof ApiError && failure.status === 404)) {
          setError(message(failure))
        }
      },
    ).finally(() => { if (active) setActivity(null) })
    return () => {
      active = false
      activeMutation.current?.abort()
    }
  }, [activeDocument])

  async function runReview() {
    if (!activeDocument) return
    const controller = new AbortController()
    activeMutation.current = controller
    setActivity('running')
    setError('')
    try {
      const result = await api.runReview(activeDocument, controller.signal)
      if (!controller.signal.aborted) setReview(result)
    } catch (failure) {
      if (!controller.signal.aborted) setError(message(failure))
    } finally {
      if (!controller.signal.aborted) setActivity(null)
    }
  }

  async function recordDecision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!activeReview) return
    const fields = new FormData(event.currentTarget)
    const outcome = fields.get('outcome')
    if (outcome !== 'acknowledged' && outcome !== 'needs_changes') return
    const decision: ReviewDecisionInput = { outcome, note: String(fields.get('note') ?? '') }
    const controller = new AbortController()
    activeMutation.current = controller
    setActivity('saving')
    setError('')
    try {
      const result = await api.recordDecision(activeReview, decision, controller.signal)
      if (!controller.signal.aborted) setReview(result)
    } catch (failure) {
      if (!controller.signal.aborted) setError(message(failure))
    } finally {
      if (!controller.signal.aborted) setActivity(null)
    }
  }

  const chosenDocument = activeDocument && documents.find((item) => item.id === activeDocument.id)
  return (
    <section id="review" tabIndex={-1} className="panel review-panel" aria-labelledby="review-title">
      <div className="panel-heading panel-heading-dark">
        <h2 id="review-title">Packet review</h2>
        {activeReview && <span className="review-state">{activeReview.decision ? 'Decision recorded' : 'Awaiting decision'}</span>}
      </div>
      <div className="panel-body form-stack">
        <div className="field-grid">
          <div className="field">
            <label htmlFor="review-project">Review project</label>
            <select id="review-project" value={projectId} disabled={Boolean(activity)} onChange={(event) => onProjectChange(event.target.value)}>
              <option value="" disabled>Select a project</option>
              {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
              {projectId && !projects.some((project) => project.id === projectId) &&
                <option value={projectId}>Selected project</option>}
            </select>
          </div>
          <div className="field">
            <label htmlFor="review-document">Review document</label>
            <select id="review-document" value={chosenDocument?.id ?? ''} disabled={loading || Boolean(activity) || documents.length === 0}
              onChange={(event) => setDocument(documents.find((item) => item.id === event.target.value) ?? null)}>
              <option value="" disabled>{loading ? 'Loading PDFs…' : 'Select a PDF'}</option>
              {documents.map((item) => <option key={item.id} value={item.id}>
                {new Date(item.uploaded_at).toLocaleString()} · {item.sha256.slice(0, 8)}
              </option>)}
            </select>
          </div>
        </div>
        {(offset > 0 || documents.length === 25) && <div className="button-group">
          <button className="secondary compact" disabled={offset === 0 || loading || Boolean(activity)}
            onClick={() => setOffset(offset - 25)}>Newer PDFs</button>
          <button className="secondary compact" disabled={documents.length < 25 || loading || Boolean(activity)}
            onClick={() => setOffset(offset + 25)}>Older PDFs</button>
        </div>}
        {activity === 'loading' && <p role="status" className="field-note">Loading saved review…</p>}
        {activity === 'running' && <p role="status" className="field-note">Reading the PDF and checking capacity…</p>}
        {error && <p role="alert" className="notice notice-error">{error}</p>}
        {!activeDocument && !loading && !error && (
          <p className="field-note">{projectId && documents.length === 0
            ? 'No PDFs on this page. Upload a file to start a review.'
            : 'Select a project and PDF to start a review.'}</p>
        )}
        {activeDocument && !activeReview && <button className="primary" disabled={Boolean(activity)} onClick={runReview}>
          Run preflight <span aria-hidden="true">→</span>
        </button>}
      </div>
      {activeReview && <ReviewResults review={activeReview} saving={activity === 'saving'} onDecision={recordDecision} />}
    </section>
  )
}
