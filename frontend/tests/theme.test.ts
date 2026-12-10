import test from 'node:test'
import assert from 'node:assert/strict'
import {
  isForceDarkPath,
  parseThemePreference,
  resolveEffectiveTheme,
} from '../src/lib/theme.ts'

test('parseThemePreference defaults unknown and empty values to system', () => {
  assert.equal(parseThemePreference(null), 'system')
  assert.equal(parseThemePreference(undefined), 'system')
  assert.equal(parseThemePreference(''), 'system')
  assert.equal(parseThemePreference('sepia'), 'system')
  assert.equal(parseThemePreference('system'), 'system')
  assert.equal(parseThemePreference('light'), 'light')
  assert.equal(parseThemePreference('dark'), 'dark')
})

test('isForceDarkPath locks public showcase, api docs, and auth routes to dark', () => {
  assert.equal(isForceDarkPath('/'), true)
  assert.equal(isForceDarkPath('/login'), true)
  assert.equal(isForceDarkPath('/register'), true)
  assert.equal(isForceDarkPath('/api-docs'), true)
  assert.equal(isForceDarkPath('/api-docs/'), true)
  assert.equal(isForceDarkPath('/api-docs/video'), true)

  assert.equal(isForceDarkPath('/workspace'), false)
  assert.equal(isForceDarkPath('/projects'), false)
  assert.equal(isForceDarkPath('/projects/123/storyboard/1'), false)
  assert.equal(isForceDarkPath('/canvas/abc'), false)
  assert.equal(isForceDarkPath('/admin/models'), false)
  assert.equal(isForceDarkPath('/account/credits'), false)
})

test('resolveEffectiveTheme honors forceDark without altering user preference semantics', () => {
  assert.equal(resolveEffectiveTheme('light', false, true), 'dark')
  assert.equal(resolveEffectiveTheme('system', false, true), 'dark')
  assert.equal(resolveEffectiveTheme('dark', true, true), 'dark')

  assert.equal(resolveEffectiveTheme('light', true, false), 'light')
  assert.equal(resolveEffectiveTheme('dark', false, false), 'dark')
  assert.equal(resolveEffectiveTheme('system', true, false), 'dark')
  assert.equal(resolveEffectiveTheme('system', false, false), 'light')
})
