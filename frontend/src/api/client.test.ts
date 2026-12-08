import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, setOperatorToken } from './client'

afterEach(() => {
  vi.unstubAllGlobals()
  setOperatorToken('')
})

describe('API client', () => {
  it('uses the in-memory workspace token on private review requests', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json([]))
    vi.stubGlobal('fetch', fetch)
    setOperatorToken('synthetic-test-workspace-token')
    await api.documents('synthetic-project')
    const options = fetch.mock.calls[0]?.[1] as RequestInit
    expect(new Headers(options.headers).get('Authorization')).toBe('Bearer synthetic-test-workspace-token')
  })

  it('requests projects with a bounded page size', async () => {
    const page = { items: [], next_offset: null }
    const fetch = vi.fn().mockResolvedValue(Response.json(page))
    vi.stubGlobal('fetch', fetch)
    await expect(api.projects(25)).resolves.toEqual(page)
    expect(fetch).toHaveBeenCalledWith('/api/v1/projects?limit=25&offset=25', { signal: expect.any(AbortSignal) })
  })

  it('propagates upload failure details and sends the file as the body', async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ detail: 'PDF exceeds the upload size limit.' }, { status: 413 }))
    vi.stubGlobal('fetch', fetch)
    const file = new File(['%PDF-1.7\n'], 'test.pdf', { type: 'application/pdf' })
    await expect(api.uploadDocument('project/id', file)).rejects.toMatchObject({
      status: 413,
      message: 'PDF exceeds the upload size limit.',
    })
    expect(fetch).toHaveBeenCalledWith('/api/v1/projects/project%2Fid/documents', {
      method: 'POST',
      headers: { 'Content-Type': 'application/pdf' },
      body: file,
      signal: expect.any(AbortSignal),
    })
  })

  it('returns a useful error when the connection fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Connection failed')))
    await expect(api.health()).rejects.toThrow('Could not reach the WattReady API.')
  })

  it('handles non-JSON errors and malformed success responses', async () => {
    vi.stubGlobal('fetch', vi.fn()
      .mockResolvedValueOnce(new Response('Bad gateway', { status: 502 }))
      .mockResolvedValueOnce(new Response('<html></html>')))
    await expect(api.health()).rejects.toMatchObject({ status: 502 })
    await expect(api.health()).rejects.toThrow('unreadable response')
  })

  it('keeps an aborted request distinguishable from a network failure', async () => {
    const controller = new AbortController()
    controller.abort()
    const error = new DOMException('Aborted', 'AbortError')
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(error))
    await expect(api.health(controller.signal)).rejects.toBe(error)
  })
})
