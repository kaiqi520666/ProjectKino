import assert from 'node:assert/strict'
import { test } from 'node:test'
import { AxiosError } from 'axios'
import { extractErrorMessage, formatElapsedSeconds } from '../src/lib/format.ts'

test('formatElapsedSeconds formats elapsed time as zero-padded MM:SS', () => {
  assert.equal(formatElapsedSeconds(-5), '00:00')
  assert.equal(formatElapsedSeconds(0), '00:00')
  assert.equal(formatElapsedSeconds(9.9), '00:09')
  assert.equal(formatElapsedSeconds(65), '01:05')
  assert.equal(formatElapsedSeconds(605), '10:05')
})

test('extractErrorMessage prioritizes backend message, handles timeout/network errors cleanly, and falls back safely', () => {
  const apiErr = new AxiosError('Request failed', 'ERR_BAD_REQUEST', undefined, undefined, {
    data: { message: '当前模型已下架' },
    status: 400,
    statusText: 'Bad Request',
    headers: {},
    config: {} as never,
  })
  assert.equal(extractErrorMessage(apiErr), '当前模型已下架')

  const timeoutErr = new AxiosError('timeout', 'ECONNABORTED')
  assert.equal(extractErrorMessage(timeoutErr), '请求超时，请稍后重试')

  const offlineErr = new AxiosError('Network Error', 'ERR_NETWORK')
  assert.equal(extractErrorMessage(offlineErr), '网络连接异常，请稍后重试')
  assert.ok(!extractErrorMessage(offlineErr).includes('Worker'))

  const serverErr = new AxiosError('Request failed with status code 502', 'ERR_BAD_RESPONSE', undefined, undefined, {
    data: '<html>Bad Gateway</html>',
    status: 502,
    statusText: 'Bad Gateway',
    headers: {},
    config: {} as never,
  })
  assert.equal(extractErrorMessage(serverErr), '服务暂时不可用，请稍后重试')

  assert.equal(extractErrorMessage(new TypeError("Cannot read properties of undefined (reading 'foo')"), '兜底提示'), '兜底提示')
  assert.equal(extractErrorMessage(new Error('Request failed with status code 500'), '兜底提示'), '兜底提示')
  assert.equal(extractErrorMessage(new Error('自定义业务异常')), '自定义业务异常')
  assert.equal(extractErrorMessage(null, '兜底提示'), '兜底提示')
})
