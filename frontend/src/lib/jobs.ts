import { API_BASE_URL, encodePathSegment, http, readStoredToken, unwrap } from './http'
import {
  isJobWatchAbortedError,
  JobFailureError,
  JobWatchAbortedError,
  watchJobStream,
  type JobOut,
} from './job-stream'

export { isJobWatchAbortedError, JobFailureError, JobWatchAbortedError, type JobOut }

export interface WatchJobOptions {
  signal?: AbortSignal
  maxPollDurationMs?: number
}

export function getJob(jobId: string, signal?: AbortSignal) {
  return unwrap<JobOut>(http.get(`/jobs/${encodePathSegment(jobId)}`, { signal }))
}

export async function watchJob(
  jobId: string,
  onProgress?: (job: JobOut) => void,
  options?: WatchJobOptions,
): Promise<JobOut> {
  const token = readStoredToken()
  const safeJobId = encodePathSegment(jobId)

  return watchJobStream({
    fetchEvents: (signal) =>
      fetch(`${API_BASE_URL}/jobs/${safeJobId}/events`, {
        headers: {
          Accept: 'text/event-stream',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        signal,
      }),
    fetchJob: (signal) => getJob(jobId, signal),
    onProgress,
    signal: options?.signal,
    maxPollDurationMs: options?.maxPollDurationMs,
  })
}
