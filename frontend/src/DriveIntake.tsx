import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { api } from './api/client'
import type { GoogleDriveStatus, ProjectPage } from './api/client'

const statusLabels = {
  unconfigured: 'Setup required',
  disconnected: 'Disconnected',
  connected: 'Connected',
  sync_error: 'Sync needs attention',
  reauthorize: 'Reconnect required',
} as const

function driveFolderId(input: string): string {
  const value = input.trim()
  if (/^[A-Za-z0-9_-]{5,128}$/.test(value)) return value
  const match = value.match(/^https:\/\/drive\.google\.com\/drive\/(?:u\/\d+\/)?folders\/([A-Za-z0-9_-]{5,128})(?:[/?#].*)?$/)
  if (!match?.[1]) throw new Error('Enter a Google Drive folder link or folder ID.')
  return match[1]
}

export function DriveIntake({ projectId, projects }: { projectId: string; projects: ProjectPage['items'] }) {
  const [source, setSource] = useState<GoogleDriveStatus | null>(null)
  const [authorizationUrl, setAuthorizationUrl] = useState('')
  const [error, setError] = useState('')
  const [statusError, setStatusError] = useState(false)
  const [pending, setPending] = useState(false)
  const [refresh, setRefresh] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    async function loadStatus() {
      try {
        const status = await api.driveStatus(controller.signal)
        if (controller.signal.aborted) return
        setSource(status)
        setStatusError(false)
        if (status.status !== 'unconfigured') timer = setTimeout(loadStatus, 15_000)
      } catch {
        if (controller.signal.aborted) return
        setStatusError(true)
      }
    }
    void loadStatus()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [refresh])

  async function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!projectId) return
    const data = new FormData(event.currentTarget)
    setError('')
    setAuthorizationUrl('')
    setPending(true)
    try {
      const folderId = driveFolderId(String(data.get('folder') ?? ''))
      const result = await api.connectDrive({ project_id: projectId, folder_id: folderId })
      setAuthorizationUrl(result.authorization_url)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not start Google Drive sign-in.')
    } finally {
      setPending(false)
    }
  }

  async function disconnect() {
    setError('')
    setPending(true)
    try {
      setSource(await api.disconnectDrive())
      setAuthorizationUrl('')
      setRefresh((value) => value + 1)
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not disconnect Google Drive.')
    } finally {
      setPending(false)
    }
  }

  const sourceProject = projects.find((project) => project.id === source?.project_id)
  return (
    <section className="panel review-panel" aria-labelledby="drive-intake-title">
      <div className="panel-heading">
        <h2 id="drive-intake-title">Google Drive intake</h2>
        {source && <strong role="status">{statusLabels[source.status]}</strong>}
      </div>
      <div className="panel-body form-stack">
        {source?.status === 'unconfigured' && <p className="field-note">
          Google Drive sign-in needs to be configured on this deployment before a folder can be connected.
        </p>}
        {source?.folder_name && <p>
          <strong>{source.folder_name}</strong>
          {sourceProject && <> · {sourceProject.name}</>}
        </p>}
        {source?.last_scan_at && <p className="field-note">
          Last scan: {new Date(source.last_scan_at).toLocaleString()}
        </p>}
        {source?.status === 'sync_error' && <p role="alert" className="notice notice-error">
          The last scan could not finish. WattReady will retry while the workspace is running.
        </p>}
        {source && source.status !== 'unconfigured' && <>
          {source.folder_name ? (
            <div className="button-group">
              <button type="button" className="secondary compact" disabled={pending} onClick={disconnect}>
                Disconnect folder
              </button>
              <button type="button" className="secondary compact" onClick={() => setRefresh((value) => value + 1)}>
                Refresh status
              </button>
            </div>
          ) : (
            <form onSubmit={connect} className="form-stack">
              <p className="field-note">
                Google grants read-only access. WattReady imports PDFs from the folder you choose for this project.
              </p>
              {!projectId && <p className="field-note">Select a project to connect its Drive folder.</p>}
              <label htmlFor="drive-folder">Google Drive folder link or ID</label>
              <input id="drive-folder" name="folder" autoComplete="off" maxLength={500} required disabled={pending} />
              <button className="primary" disabled={!projectId || pending}>
                {pending ? 'Preparing sign-in…' : 'Connect Google Drive'}
              </button>
              {authorizationUrl && <div className="button-group">
                <a className="primary" href={authorizationUrl} target="_blank" rel="noopener noreferrer">
                  Continue with Google in a new tab
                </a>
                <button type="button" className="secondary compact" onClick={() => setRefresh((value) => value + 1)}>
                  Refresh status after sign-in
                </button>
              </div>}
            </form>
          )}
        </>}
        {statusError && <div className="notice notice-error">
          <p role="alert">Could not check the Google Drive connection.</p>
          <button type="button" className="secondary compact" onClick={() => setRefresh((value) => value + 1)}>
            Check again
          </button>
        </div>}
        {error && <p role="alert" className="notice notice-error">{error}</p>}
      </div>
    </section>
  )
}
