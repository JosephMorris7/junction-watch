export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) { super(message); this.status = status }
}

export async function api<T>(url: string, method = 'GET', body?: unknown): Promise<T> {
  const response = await fetch('/api' + url, {
    method,
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    if (response.status === 401 && url !== '/login') window.dispatchEvent(new Event('logout'))
    throw new ApiError(describe(data.detail) || `Request failed (${response.status})`, response.status)
  }
  return data as T
}

function describe(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) return detail.map((d: { msg: string }) => d.msg.replace('Value error, ', '')).join('. ')
  return ''
}

export function upload<T>(file: File, onProgress: (fraction: number) => void): Promise<T> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest()
    request.open('POST', '/api/videos')
    request.upload.onprogress = e => e.lengthComputable && onProgress(e.loaded / e.total)
    request.onload = () => {
      let data: { detail?: unknown } = {}
      try { data = JSON.parse(request.responseText) } catch { /* not JSON */ }
      if (request.status < 300) resolve(data as T)
      else reject(new Error(describe(data.detail) || `Upload failed (${request.status})`))
    }
    request.onerror = () => reject(new Error('Upload failed. Check that the server is running.'))
    const form = new FormData()
    form.append('file', file)
    request.send(form)
  })
}
