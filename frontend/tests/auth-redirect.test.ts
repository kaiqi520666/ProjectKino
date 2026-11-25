import assert from 'node:assert/strict'
import test from 'node:test'
import { resolvePostLoginTarget } from '../src/lib/auth-redirect.ts'

test('resolvePostLoginTarget defaults home, auth routes, empty, and unsafe paths to /workspace', () => {
  assert.equal(resolvePostLoginTarget(undefined), '/workspace')
  assert.equal(resolvePostLoginTarget(''), '/workspace')
  assert.equal(resolvePostLoginTarget('/'), '/workspace')
  assert.equal(resolvePostLoginTarget('/#works'), '/workspace')
  assert.equal(resolvePostLoginTarget('/login'), '/workspace')
  assert.equal(resolvePostLoginTarget('/login?next=/workspace'), '/workspace')
  assert.equal(resolvePostLoginTarget('/register'), '/workspace')
  assert.equal(resolvePostLoginTarget('//evil.example/phish'), '/workspace')
  assert.equal(resolvePostLoginTarget('https://evil.example'), '/workspace')
})

test('resolvePostLoginTarget preserves valid in-app workspace and studio destinations', () => {
  assert.equal(resolvePostLoginTarget('/workspace'), '/workspace')
  assert.equal(resolvePostLoginTarget('/projects'), '/projects')
  assert.equal(resolvePostLoginTarget('/studio/123?tab=script'), '/studio/123?tab=script')
  assert.equal(resolvePostLoginTarget('/admin/settings'), '/admin/settings')
})
