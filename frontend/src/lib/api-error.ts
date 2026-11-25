import axios from 'axios'

import { extractErrorMessage } from './format'
import { JobFailureError } from './job-stream'

export function apiErrorMessage(error: unknown): string {
  return extractErrorMessage(error, '请求失败')
}

export function isRetryableApiError(error: unknown): boolean {
  if (error instanceof JobFailureError) return error.retryable
  if (axios.isAxiosError(error)) {
    const status = error.response?.status
    if (!status) return true
    if (status === 402 || status === 401 || status === 403 || status === 400 || status === 422) return false
    if (status === 408 || status === 429 || status >= 500) return true
    return false
  }
  return true
}
