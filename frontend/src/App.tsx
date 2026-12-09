import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, projectPageSize, setOperatorToken } from './api/client'
import type { DocumentReceipt, ProjectPage } from './api/client'
import { ReviewPanel } from './ReviewPanel'
import { DriveIntake } from './DriveIntake'

type Connection = 'Checking API' | 'API online' | 'API unavailable'

function Wordmark() {
  return (
    <a href="#workspace" className="wordmark">
      <span className="solar-mark" aria-hidden="true"><i /><i /><i /><i /></span>
      WattReady<span className="wordmark-ai">AI</span>
    </a>
  )
}

const formatDate = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'Something went wrong. Try again.'
}

export function App() {
  const [signedIn, setSignedIn] = useState(false)
  const [checking, setChecking] = useState(false)
  const [googleEnabled, setGoogleEnabled] = useState(false)
  const [email, setEmail] = useState<string | null>(null)
  const [error, setError] = useState(() => new URLSearchParams(window.location.search).get('signin') === 'failed'
    ? 'Google sign-in could not finish. Start again from this page.'
    : '')

  useEffect(() => {
    const controller = new AbortController()
    api.session(controller.signal).then(
      (session) => {
        if (controller.signal.aborted) return
        setGoogleEnabled(session.google_enabled)
        setEmail(session.email ?? null)
      },
      () => { /* Keep the existing preview-token form available when session lookup fails. */ },
    )
    return () => controller.abort()
  }, [])

  async function signIn(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const token = String(new FormData(event.currentTarget).get('token') ?? '').trim()
    setOperatorToken(token)
    setChecking(true)
    setError('')
    try {
      await api.projects()
      setSignedIn(true)
    } catch (failure) {
      setOperatorToken('')
      setError(errorMessage(failure))
    } finally {
      setChecking(false)
    }
  }

  async function signOut() {
    if (email) await api.signOut()
    setOperatorToken('')
    setEmail(null)
    setSignedIn(false)
  }

  if (signedIn || email) {
    return <Workspace key={email ?? 'preview'} email={email} signOut={signOut} />
  }
  const tokenForm = (
    <form className="form-stack" onSubmit={signIn}>
      <label htmlFor="access-token">Workspace access token</label>
      <input id="access-token" name="token" type="password" autoComplete="current-password"
        autoCapitalize="none" spellCheck={false} required />
      <button className="primary" disabled={checking}>
        {checking ? 'Checking access…' : 'Open workspace'}
        <span aria-hidden="true">→</span>
      </button>
    </form>
  )
  return (
    <>
      <header className="masthead">
        <div className="frame masthead-inner">
          <Wordmark />
          <span className="masthead-label">Solar interconnection</span>
        </div>
      </header>
      <main id="workspace" tabIndex={-1} className="frame sign-in-grid">
        <section className="intro-block" aria-labelledby="intro-title">
          <div className="intro-copy">
            <h1 id="intro-title">Solar packet<br />preflight<span>.</span></h1>
            <p>Upload an application PDF, check extracted values against the evidence, and export a review.</p>
          </div>
          <div className="schematic" aria-hidden="true">
            <div className="panel-array">
              {Array.from({ length: 12 }, (_, index) => <span key={index} />)}
            </div>
            <div className="schematic-output"><i /><span>DC</span><i /></div>
          </div>
        </section>
        <section className="panel login-panel" aria-labelledby="login-title">
          <div className="panel-heading panel-heading-accent"><h2 id="login-title">Workspace access</h2></div>
          <div className="panel-body">
            {googleEnabled && <a className="primary" href="/api/v1/auth/google/start">
              Sign in with Google <span aria-hidden="true">→</span>
            </a>}
            {!googleEnabled && <p className="field-note mb-3">
              Google sign-in hasn’t been configured for this deployment.
            </p>}
            {googleEnabled ? (
              <details className="mt-5">
                <summary className="text-action cursor-pointer">Use a preview access token</summary>
                {tokenForm}
              </details>
            ) : tokenForm}
            {error && <p role="alert" className="notice notice-error mt-3">{error}</p>}
          </div>
        </section>
      </main>
    </>
  )
}

function Workspace({ email, signOut }: { email: string | null; signOut: () => Promise<void> }) {
  const [signOutError, setSignOutError] = useState('')
  const [connection, setConnection] = useState<Connection>('Checking API')
  const [refresh, setRefresh] = useState(0)
  const [page, setPage] = useState<ProjectPage | null>(null)
  const [offset, setOffset] = useState(0)
  const [projectId, setProjectId] = useState('')
  const [loading, setLoading] = useState(true)
  const [listError, setListError] = useState('')
  const [projectError, setProjectError] = useState('')
  const [uploadError, setUploadError] = useState('')
  const [saving, setSaving] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [created, setCreated] = useState('')
  const [receipt, setReceipt] = useState<DocumentReceipt | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    setConnection('Checking API')
    api.health(controller.signal).then(
      () => setConnection('API online'),
      () => {
        if (!controller.signal.aborted) setConnection('API unavailable')
      },
    )
    return () => controller.abort()
  }, [refresh])

  useEffect(() => {
    const controller = new AbortController()
    setLoading(true)
    setListError('')
    api.projects(offset, controller.signal).then(
      (result) => {
        setPage(result)
        setLoading(false)
      },
      (error: unknown) => {
        if (controller.signal.aborted) return
        setPage(null)
        setListError(errorMessage(error))
        setLoading(false)
      },
    )
    return () => controller.abort()
  }, [offset, refresh])

  async function createProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    setSaving(true)
    setProjectError('')
    setCreated('')
    try {
      const project = await api.createProject({
        name: String(fields.get('name') ?? ''),
        jurisdiction: String(fields.get('jurisdiction') ?? ''),
        utility_name: String(fields.get('utility') ?? '').trim() || null,
      })
      form.reset()
      setCreated(`Created ${project.name}.`)
      setProjectId(project.id)
      setOffset(0)
      setRefresh((previous) => previous + 1)
    } catch (error) {
      setProjectError(errorMessage(error))
    } finally {
      setSaving(false)
    }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    const file = fields.get('document')
    if (!(file instanceof File) || !file.size || !projectId) {
      setUploadError('Select a project and a PDF.')
      return
    }

    setUploading(true)
    setUploadError('')
    setReceipt(null)
    try {
      setReceipt(await api.uploadDocument(projectId, file))
      form.reset()
    } catch (error) {
      setUploadError(errorMessage(error))
    } finally {
      setUploading(false)
    }
  }

  const projects = page?.items ?? []
  const selectedProject = projects.find((project) => project.id === projectId)

  return (
    <>
      <a className="skip-link" href="#workspace">Skip to workspace</a>
      <header className="masthead">
        <div className="frame masthead-inner">
          <Wordmark />
          <nav aria-label="Workspace" className="workspace-nav">
            <a href="#projects">Projects</a>
            <a href="#intake">Intake</a>
            <a href="#review">Review</a>
          </nav>
          <div className="masthead-actions">
            <span role="status" className="connection" data-connection={connection === 'API online' ? 'online' : 'other'}>
              <i aria-hidden="true" />{connection}
            </span>
            {email && <span className="break-all text-sm">{email}</span>}
            <button type="button" className="sign-out" onClick={() => {
              setSignOutError('')
              void signOut().catch((failure) => setSignOutError(errorMessage(failure)))
            }}>Sign out</button>
          </div>
        </div>
      </header>

      <main id="workspace" tabIndex={-1} className="frame workspace">
        {signOutError && <p role="alert" className="notice notice-error mb-3">{signOutError}</p>}
        <section className="workspace-intro" aria-labelledby="workspace-title">
          <div>
            <h1 id="workspace-title">Interconnection<br className="hidden sm:block" /> workspace<span>.</span></h1>
            <p>Prepare solar application packets and review the evidence behind each finding.</p>
          </div>
          <div className="workspace-shortcuts">
            <a href="#new-project" className="primary">New project <span aria-hidden="true">＋</span></a>
            <a href="#intake" className="secondary">Upload PDF <span aria-hidden="true">↓</span></a>
          </div>
        </section>

        <div className="dashboard-grid">
          <section id="projects" tabIndex={-1} className="panel projects-panel" aria-labelledby="projects-title">
            <div className="panel-heading">
              <h2 id="projects-title">Solar projects</h2>
              <button type="button" className="secondary compact" disabled={loading}
                onClick={() => setRefresh((previous) => previous + 1)}>Refresh</button>
            </div>
            {loading && <p className="panel-body muted" role="status">Loading projects…</p>}
            {!loading && listError && <p className="panel-body notice-error" role="alert">{listError}</p>}
            {!loading && page && projects.length === 0 && (
              <div className="empty panel-body">
                <strong>No projects yet</strong>
                <p>Create a project to start document intake.</p>
                <a href="#new-project" className="text-action">Create your first project</a>
              </div>
            )}
            {!loading && projects.length > 0 && (
              <ul className="project-list">
                {projects.map((project) => (
                  <li key={project.id} className="project-row" data-current={project.id === projectId}>
                    <button type="button" aria-pressed={project.id === projectId} onClick={() => setProjectId(project.id)}>
                      <span className="project-identity">
                        <strong>{project.name}</strong>
                        <span>{[project.jurisdiction, project.utility_name].filter(Boolean).join(' · ')}</span>
                      </span>
                      <time dateTime={project.created_at}>{formatDate.format(new Date(project.created_at))}</time>
                      <span className="project-select">{project.id === projectId ? 'Selected' : 'Select'}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {!loading && page && (offset > 0 || page.next_offset !== null) && (
              <div className="panel-footer">
                <button type="button" className="secondary compact" disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - projectPageSize))}>Previous</button>
                <button type="button" className="secondary compact" disabled={page.next_offset === null}
                  onClick={() => setOffset(page.next_offset ?? offset)}>Next</button>
              </div>
            )}
          </section>

          <section id="new-project" tabIndex={-1} className="panel new-project-panel" aria-labelledby="new-project-title">
            <div className="panel-heading panel-heading-accent"><h2 id="new-project-title">New project</h2></div>
            <form onSubmit={createProject} className="panel-body form-stack">
              <label htmlFor="project-name">Project name</label>
              <input id="project-name" name="name" maxLength={160} required />
              <label htmlFor="jurisdiction">Jurisdiction</label>
              <input id="jurisdiction" name="jurisdiction" maxLength={160} required />
              <label htmlFor="utility">Utility <span className="muted">(optional)</span></label>
              <input id="utility" name="utility" maxLength={160} />
              <button className="primary" disabled={saving}>{saving ? 'Creating…' : 'Create project'}<span aria-hidden="true">＋</span></button>
              {projectError && <p role="alert" className="notice notice-error">{projectError}</p>}
              {created && <p role="status" className="notice notice-success">{created}</p>}
            </form>
          </section>

          <section id="intake" tabIndex={-1} className="panel intake-panel" aria-labelledby="intake-title">
            <div className="panel-heading">
              <h2 id="intake-title">Document intake</h2>
              <a className="text-action" href="/wattready-demo.pdf" download>Download sample PDF</a>
            </div>
            <form onSubmit={upload} className="panel-body form-stack">
              <div className="field-grid">
                <div className="field">
                  <label htmlFor="upload-project">Project</label>
                  <select id="upload-project" name="project" value={projectId} required
                    disabled={uploading || loading || (!projects.length && !projectId)}
                    onChange={(event) => setProjectId(event.target.value)}>
                    <option value="" disabled>Select a project</option>
                    {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
                    {projectId && !selectedProject && <option value={projectId}>Selected project</option>}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="upload-file">PDF document</label>
                  <input id="upload-file" name="document" type="file" accept=".pdf,application/pdf"
                    aria-describedby="file-help" required disabled={uploading} />
                </div>
              </div>
              <p id="file-help" className="field-note">Use a text-based test PDF. WattReady starts preflight automatically after upload.</p>
              <button className="primary" disabled={uploading || loading || !projectId}>
                {uploading ? 'Uploading…' : 'Upload PDF'}<span aria-hidden="true">↑</span>
              </button>
              {uploadError && <p role="alert" className="notice notice-error">{uploadError}</p>}
              {receipt && receipt.project_id === projectId && (
                <div className="notice notice-success receipt">
                  <span role="status">PDF quarantined.</span>
                  <a href="#review" className="text-action">Review this PDF <span aria-hidden="true">↓</span></a>
                </div>
              )}
            </form>
          </section>
        </div>
        <DriveIntake projectId={projectId} projects={projects} />
        <ReviewPanel projects={projects} projectId={projectId} onProjectChange={setProjectId} uploaded={receipt} />
      </main>
    </>
  )
}
