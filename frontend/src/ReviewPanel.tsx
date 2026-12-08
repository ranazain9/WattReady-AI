import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { api, ApiError } from './api/client'
import type { DocumentReceipt, PacketReview, ProjectPage, ReviewDecisionInput } from './api/client'

function message(error: unknown) {
  return error instanceof Error ? error.message : 'Could not finish the request.'
}

export function ReviewPanel({ projects, uploaded }: {
  projects: ProjectPage['items']
  uploaded: DocumentReceipt | null
}) {
  const [projectId, setProjectId] = useState('')
  const [documents, setDocuments] = useState<DocumentReceipt[]>([])
  const [offset, setOffset] = useState(0)
  const [document, setDocument] = useState<DocumentReceipt | null>(null)
  const [review, setReview] = useState<PacketReview | null>(null)
  const [loading, setLoading] = useState(false)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')

  const lastUpload = useRef<DocumentReceipt | null>(null)

  useEffect(() => {
    if (uploaded && uploaded !== lastUpload.current && !working) {
      lastUpload.current = uploaded
      setProjectId(uploaded.project_id)
      setOffset(0)
      setDocument(uploaded)
    }
  }, [uploaded, working])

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
    if (!document) return
    let active = true
    setWorking(true)
    setError('')
    api.getReview(document).then(
      (result) => { if (active) setReview(result) },
      (failure) => {
        if (active && !(failure instanceof ApiError && failure.status === 404)) {
          setError(message(failure))
        }
      },
    ).finally(() => { if (active) setWorking(false) })
    return () => { active = false }
  }, [document])

  async function runReview() {
    if (!document) return
    setWorking(true)
    setError('')
    try {
      setReview(await api.runReview(document))
    } catch (failure) {
      setError(message(failure))
    } finally {
      setWorking(false)
    }
  }

  async function recordDecision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!review) return
    const fields = new FormData(event.currentTarget)
    const outcome = fields.get('outcome')
    if (outcome !== 'acknowledged' && outcome !== 'needs_changes') return
    const decision: ReviewDecisionInput = { outcome, note: String(fields.get('note') ?? '') }
    setWorking(true)
    setError('')
    try {
      setReview(await api.recordDecision(review, decision))
    } catch (failure) {
      setError(message(failure))
    } finally {
      setWorking(false)
    }
  }

  const chosenDocument = document && documents.find((item) => item.id === document.id)
  return (
    <section id="review" className="panel mt-6">
      <h2>Packet review</h2>
      <p className="mt-2 text-sm text-[#40554b]">Check the application’s DC capacity against the values extracted from its PDF. Utility readiness requires a verified rule set.</p>
      <div className="mt-5 grid gap-4 sm:grid-cols-2">
        <label>Review project
          <select value={projectId} disabled={working} onChange={(event) => {
            setProjectId(event.target.value)
            setDocuments([])
            setDocument(null)
            setOffset(0)
          }}>
            <option value="" disabled>Select a project</option>
            {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
            {projectId && !projects.some((project) => project.id === projectId) &&
              <option value={projectId}>Selected project</option>}
          </select>
        </label>
        <label>Review document
          <select value={chosenDocument?.id ?? ''} disabled={loading || working || documents.length === 0}
            onChange={(event) => setDocument(documents.find((item) => item.id === event.target.value) ?? null)}>
            <option value="" disabled>{loading ? 'Loading PDFs…' : 'Select a PDF'}</option>
            {documents.map((item) => <option key={item.id} value={item.id}>
              {new Date(item.uploaded_at).toLocaleString()} · {item.sha256.slice(0, 8)}
            </option>)}
          </select>
        </label>
      </div>
      {(offset > 0 || documents.length === 25) && <div className="mt-3 flex gap-3">
        <button className="secondary" disabled={offset === 0 || loading || working}
          onClick={() => setOffset(offset - 25)}>Newer PDFs</button>
        <button className="secondary" disabled={documents.length < 25 || loading || working}
          onClick={() => setOffset(offset + 25)}>Older PDFs</button>
      </div>}
      {projectId && documents.length === 0 && !loading && !error && <p className="mt-3 text-sm">No PDFs on this page.</p>}
      {working && <p role="status" className="mt-3 text-sm">Checking review status…</p>}
      {error && <p role="alert" className="mt-3 text-sm text-red-800">{error}</p>}
      {document && !review && <button className="primary mt-4" disabled={working} onClick={runReview}>
        Run preflight
      </button>}
      {review && <div className="mt-6 grid gap-5">
        <dl className="grid grid-cols-2 gap-3 rounded-xl bg-[#edf4e9] p-4 sm:grid-cols-4">
          {[
            ['Module count', review.facts.module_count],
            ['Module rating (W)', review.facts.module_rating_w],
            ['Declared DC (kW)', review.facts.declared_dc_kw],
            ['Calculated DC (kW)', review.facts.calculated_dc_kw],
          ].map(([label, value]) => <div key={label}>
            <dt className="text-sm text-[#40554b]">{label}</dt>
            <dd className="font-semibold">{value ?? 'Unknown'}</dd>
          </div>)}
        </dl>
        <ul className="grid gap-2 text-sm">
          {review.checks.map((check) => <li className="rounded-lg border border-[#dce6da] p-3" key={check.kind}>
            <strong>{check.kind === 'dc_capacity' ? 'DC capacity' : check.kind === 'ul1741_certificate' ? 'UL 1741 certificate' : 'Utility requirements'}</strong>
            {' · '}{check.outcome.toUpperCase()}
            <p className="mt-1">{check.message}</p>
            {check.source && <a className="mt-2 block underline" href={check.source.url}
              target="_blank" rel="noreferrer">
              {check.source.document_version} · {check.source.page_or_section}
            </a>}
          </li>)}
        </ul>
        {review.facts.evidence.length > 0 && <details className="text-sm">
          <summary className="cursor-pointer font-semibold">PDF evidence</summary>
          <ul className="mt-2 grid gap-2">
            {review.facts.evidence.map((item, index) => <li key={index}>
              Page {item.page_number} · <q>{item.excerpt}</q>
            </li>)}
          </ul>
        </details>}
        {review.decision ? <div className="rounded-lg border border-[#dce6da] p-3 text-sm break-words">
          <strong>{review.decision.outcome === 'acknowledged' ? 'Operator acknowledged' : 'Operator requested changes'}</strong>
          <p>{review.decision.note}</p>
          <time dateTime={review.decision.decided_at}>{new Date(review.decision.decided_at).toLocaleString()}</time>
        </div> : <form onSubmit={recordDecision} className="grid gap-3">
          <label>Operator decision
            <select name="outcome" defaultValue="" required>
              <option disabled value="">Select a decision</option>
              <option value="acknowledged">Acknowledge findings</option>
              <option value="needs_changes">Request changes</option>
            </select>
          </label>
          <label>Decision note<input name="note" maxLength={4000} required /></label>
          <button className="primary justify-self-start" disabled={working}>Record decision</button>
        </form>}
        <a className="justify-self-start text-sm font-medium underline" download={`wattready-review-${review.id}.json`}
          href={`data:application/json;charset=utf-8,${encodeURIComponent(JSON.stringify(review, null, 2))}`}>
          Download preflight report (JSON)
        </a>
      </div>}
    </section>
  )
}
