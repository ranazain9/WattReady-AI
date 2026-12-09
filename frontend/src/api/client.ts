import type { components, paths } from './schema'

type HealthRoute = paths['/api/v1/health']['get']
type ProjectRoutes = paths['/api/v1/projects']
type UploadRoute = paths['/api/v1/projects/{project_id}/documents']['post']
type Health = HealthRoute['responses'][200]['content']['application/json']
export type ProjectInput = ProjectRoutes['post']['requestBody']['content']['application/json']
export type ProjectPage = ProjectRoutes['get']['responses'][200]['content']['application/json']
export type GoogleDriveStatus = components['schemas']['GoogleDriveStatus']
export type GoogleDriveConnect = components['schemas']['GoogleDriveConnect']
export type PreflightStatus = components['schemas']['PreflightStatus']
export type PacketReview = components['schemas']['PacketReview']
export type ReviewDecisionInput = components['schemas']['ReviewDecisionInput']
export type DocumentReceipt = UploadRoute['responses'][201]['content']['application/json']

export class ApiError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message)
    this.name = 'ApiError'
  }
}

function responseMessage(body: unknown, status: number): string {
  if (typeof body === 'object' && body !== null && 'detail' in body) {
    if (typeof body.detail === 'string') return body.detail
    if (status === 422) return 'Check the submitted fields and try again.'
  }
  return `The API returned an error (HTTP ${status}).`
}

let operatorToken = ''

export function setOperatorToken(token: string) {
  operatorToken = token
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    const options = { ...init }
    if (operatorToken) {
      const headers = new Headers(init?.headers)
      headers.set('Authorization', `Bearer ${operatorToken}`)
      options.headers = headers
    }
    const deadline = AbortSignal.timeout(30_000)
    options.signal = init?.signal ? AbortSignal.any([init.signal, deadline]) : deadline
    response = await fetch(`/api/v1${path}`, options)
  } catch (error) {
    if (init?.signal?.aborted) throw error
    throw new ApiError('Could not reach the WattReady API. Try again.')
  }

  let body: unknown
  try {
    body = await response.json()
  } catch (error) {
    if (init?.signal?.aborted) throw error
    if (response.ok) throw new ApiError('The API returned an unreadable response.', response.status)
  }
  if (!response.ok) throw new ApiError(responseMessage(body, response.status), response.status)
  return body as T
}

export const projectPageSize = 25

export const api = {
  driveStatus: (signal?: AbortSignal) => request<GoogleDriveStatus>('/drive', { signal }),
  connectDrive: (data: GoogleDriveConnect) =>
    request<components['schemas']['GoogleDriveAuthorization']>('/drive/connect', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    }),
  disconnectDrive: () => request<GoogleDriveStatus>('/drive', { method: 'DELETE' }),
  session: (signal?: AbortSignal) =>
    request<components['schemas']['WorkspaceSession']>('/auth/session', { signal }),
  signOut: async () => {
    const response = await fetch('/api/v1/auth/logout', {
      method: 'POST',
      signal: AbortSignal.timeout(30_000),
    })
    if (!response.ok) throw new ApiError('Could not sign out. Try again.', response.status)
  },
  health: (signal?: AbortSignal) => request<Health>('/health', { signal }),
  projects: (offset = 0, signal?: AbortSignal) =>
    request<ProjectPage>(`/projects?limit=${projectPageSize}&offset=${offset}`, { signal }),
  createProject: (data: ProjectInput) =>
    request<ProjectPage['items'][number]>('/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    }),
  documents: (projectId: string, offset = 0) =>
    request<DocumentReceipt[]>(`/projects/${encodeURIComponent(projectId)}/documents?offset=${offset}`),
  preflightStatus: (document: DocumentReceipt, signal?: AbortSignal) =>
    request<PreflightStatus>(
      `/projects/${document.project_id}/documents/${document.id}/review/status`, { signal },
    ),
  getReview: (document: DocumentReceipt, signal?: AbortSignal) =>
    request<PacketReview>(`/projects/${document.project_id}/documents/${document.id}/review`, { signal }),
  runReview: (document: DocumentReceipt, signal?: AbortSignal) =>
    request<PacketReview>(`/projects/${document.project_id}/documents/${document.id}/review`, {
      method: 'POST',
      signal,
    }),
  recordDecision: (review: PacketReview, data: ReviewDecisionInput, signal?: AbortSignal) =>
    request<PacketReview>(`/projects/${review.project_id}/documents/${review.document_id}/review/decision`, {
      method: 'POST',
      signal,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data),
    }),
  uploadDocument: (projectId: string, file: File) =>
    request<DocumentReceipt>(`/projects/${encodeURIComponent(projectId)}/documents`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/pdf' },
      body: file,
    }),
}
