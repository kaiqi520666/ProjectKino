import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { test } from 'node:test'

function collectVueFiles(dir: string): string[] {
  const results: string[] = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      results.push(...collectVueFiles(full))
    } else if (entry.isFile() && entry.name.endsWith('.vue')) {
      results.push(full)
    }
  }
  return results
}

test('no Vue component outside UiButton.vue bypasses UiButton with raw class="ui-button"', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const violations: string[] = []

  for (const file of collectVueFiles(srcRoot)) {
    if (path.basename(file) === 'UiButton.vue') continue
    const content = readFileSync(file, 'utf8')
    if (/\bclass="[^"]*\bui-button\b/u.test(content)) {
      violations.push(path.relative(srcRoot, file))
    }
  }

  assert.deepEqual(violations, [])
})

test('WorkspaceLayout does not eagerly import admin.css for non-admin users', () => {
  const layoutPath = path.resolve(import.meta.dirname, '..', 'src', 'layouts', 'WorkspaceLayout.vue')
  const content = readFileSync(layoutPath, 'utf8')
  assert.ok(!content.includes('styles/admin.css'))
})
