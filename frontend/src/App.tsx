import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api, projectPageSize, setOperatorToken } from './api/client'
import type { DocumentReceipt, ProjectPage } from './api/client'
import { ReviewPanel } from './ReviewPanel'

type Connection = 'Checking API' | 'API online' | 'API unavailable'

const formatDate = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' })

function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'Something went wrong. Try again.'
}

export function App() {
  const [signedIn, setSignedIn] = useState(false)
  const [checking, setChecking] = useState(false)
  const [error, setError] = useState('')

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

  if (signedIn) {
    return <Workspace signOut={() => { setOperatorToken(''); setSignedIn(false) }} />
  }
  return (
    <main className="mx-auto max-w-lg px-5 py-14">
      <section className="panel">
        <h1 className="text-3xl font-bold tracking-tight">WattReady AI</h1>
        <p className="mt-2 text-[#40554b]">Sign in to your interconnection workspace.</p>
        <form className="mt-5 grid gap-4" onSubmit={signIn}>
          <label>Workspace access token
            <input name="token" type="password" autoComplete="current-password" required />
          </label>
          <button className="primary justify-self-start" disabled={checking}>
            {checking ? 'Checking…' : 'Open workspace'}
          </button>
          {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
        </form>
      </section>
    </main>
  )
}

function Workspace({ signOut }: { signOut: () => void }) {
  const [connection, setConnection] = useState<Connection>('Checking API')
  const [refresh, setRefresh] = useState(0)
  const [page, setPage] = useState<ProjectPage | null>(null)
  const [offset, setOffset] = useState(0)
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
    const projectId = fields.get('project')
    if (!(file instanceof File) || !file.size || typeof projectId !== 'string' || !projectId) {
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

  return (
    <div className="min-h-screen">
      <a className="sr-only focus:not-sr-only focus:absolute focus:m-2 focus:bg-white focus:p-3"
        href="#workspace">Skip to workspace</a>
      <header className="bg-[#102b26] text-[#f4f8ef]">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-5 py-4 sm:px-8">
          <a href="#workspace" className="flex items-center gap-3 text-lg font-bold tracking-tight">
            <span aria-hidden="true" className="grid size-8 place-items-center rounded-lg bg-[#d5ef94] text-xl text-[#102b26]">☀</span>
            WattReady AI
          </a>
          <nav aria-label="Workspace" className="flex gap-5 text-sm font-medium text-[#dce9db]">
            <a className="hover:underline" href="#projects">Projects</a>
            <a className="hover:underline" href="#intake">Document intake</a>
            <a className="hover:underline" href="#review">Review</a>
            <button type="button" className="hover:underline" onClick={signOut}>Sign out</button>
          </nav>
          <div role="status" className="flex items-center gap-2 text-sm text-[#dce9db]">
            <span aria-hidden="true" className={connection === 'API online' ? 'size-2 rounded-full bg-[#d5ef94]' : 'size-2 rounded-full bg-[#eac781]'} />
            {connection}
          </div>
        </div>
      </header>

      <main id="workspace" className="mx-auto max-w-7xl px-5 py-9 sm:px-8 sm:py-12">
        <section className="mb-8 rounded-2xl bg-[#e3ecd9] px-6 py-8 sm:px-9">
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">Interconnection workspace</h1>
          <p className="mt-3 max-w-xl text-[#40554b]">Register solar projects and collect the PDFs for their interconnection applications.</p>
        </section>

        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
          <section id="projects" className="panel">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2>Solar projects</h2>
              <button type="button" className="secondary" disabled={loading}
                onClick={() => setRefresh((previous) => previous + 1)}>Refresh</button>
            </div>
            {loading && <p className="mt-5 text-sm" role="status">Loading projects…</p>}
            {!loading && listError && <p className="mt-5 text-sm text-red-800" role="alert">{listError}</p>}
            {!loading && page?.items.length === 0 && (
              <p className="mt-5 rounded-xl border border-dashed border-[#b9cbbd] p-6 text-sm text-[#40554b]">
                No projects yet. Create a project to start document intake.
              </p>
            )}
            {!loading && page && page.items.length > 0 && (
              <>
                <ul className="mt-3 divide-y divide-[#e1e9df]">
                  {page.items.map((project) => (
                    <li key={project.id} className="flex flex-wrap justify-between gap-x-4 gap-y-1 py-4">
                      <div className="min-w-0">
                        <p className="font-semibold break-words">{project.name}</p>
                        <p className="text-sm break-words text-[#40554b]">
                          {[project.jurisdiction, project.utility_name].filter(Boolean).join(' · ')}
                        </p>
                      </div>
                      <time dateTime={project.created_at} className="text-sm text-[#40554b]">
                        {formatDate.format(new Date(project.created_at))}
                      </time>
                    </li>
                  ))}
                </ul>
                {(offset > 0 || page.next_offset !== null) && (
                  <div className="mt-3 flex gap-3">
                    <button className="secondary" disabled={offset === 0}
                      onClick={() => setOffset(Math.max(0, offset - projectPageSize))}>Previous</button>
                    <button className="secondary" disabled={page.next_offset === null}
                      onClick={() => setOffset(page.next_offset ?? offset)}>Next</button>
                  </div>
                )}
              </>
            )}
          </section>

          <div className="grid gap-6">
            <section className="panel">
              <h2>New project</h2>
              <form onSubmit={createProject} className="mt-4 grid gap-4">
                <label>Project name<input name="name" maxLength={160} required /></label>
                <label>Jurisdiction<input name="jurisdiction" maxLength={160} required /></label>
                <label>Utility <span className="font-normal text-[#40554b]">(optional)</span>
                  <input name="utility" maxLength={160} />
                </label>
                <button className="primary justify-self-start" disabled={saving}>
                  {saving ? 'Creating…' : 'Create project'}
                </button>
                {projectError && <p role="alert" className="text-sm text-red-800">{projectError}</p>}
                {created && <p role="status" className="text-sm break-words">{created}</p>}
              </form>
            </section>
            <section id="intake" className="panel">
              <h2>Document intake</h2>
              <p className="mt-2 text-sm text-[#40554b]">Upload a text-based application PDF. Files stay in quarantine and cannot be downloaded here.</p>
              <a className="mt-2 inline-block text-sm font-medium underline" href="/wattready-demo.pdf" download>
                Download a synthetic example PDF
              </a>
              <form onSubmit={upload} className="mt-4 grid gap-4">
                <label>Project
                  <select name="project" defaultValue="" required disabled={loading || !page?.items.length}>
                    <option value="" disabled>Select a project from the current page</option>
                    {page?.items.map((project) => (
                      <option key={project.id} value={project.id}>{project.name}</option>
                    ))}
                  </select>
                </label>
                <label>PDF document<input name="document" type="file" accept=".pdf,application/pdf" required /></label>
                <button className="primary justify-self-start" disabled={uploading || loading || !page?.items.length}>
                  {uploading ? 'Uploading…' : 'Upload PDF'}
                </button>
                {uploadError && <p role="alert" className="text-sm text-red-800">{uploadError}</p>}
                {receipt && (
                  <p role="status" className="text-sm break-words">
                    PDF quarantined. Document ID <span className="font-mono">{receipt.id}</span>
                  </p>
                )}
              </form>
            </section>
          </div>
        </div>
        <ReviewPanel projects={page?.items ?? []} uploaded={receipt} />
      </main>
    </div>
  )
}
