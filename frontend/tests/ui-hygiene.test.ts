import assert from 'node:assert/strict'
import { readdirSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { test } from 'node:test'

function collectFiles(dir: string, ext: string): string[] {
  const results: string[] = []
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name)
    if (entry.isDirectory()) {
      results.push(...collectFiles(full, ext))
    } else if (entry.isFile() && entry.name.endsWith(ext)) {
      results.push(full)
    }
  }
  return results
}

function stripStyleBlocks(sfc: string): string {
  return sfc.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gu, '')
}

test('no Vue component outside UiButton.vue bypasses UiButton with raw ui-button class bindings', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const violations: string[] = []

  for (const file of collectFiles(srcRoot, '.vue')) {
    if (path.basename(file) === 'UiButton.vue') continue
    const templateAndScript = stripStyleBlocks(readFileSync(file, 'utf8'))
    if (/\bui-button\b/u.test(templateAndScript)) {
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

test('admin view pages do not duplicate admin-page-shell provided by AdminLayout', () => {
  const adminViewsRoot = path.resolve(import.meta.dirname, '..', 'src', 'features', 'admin', 'views')
  const violations: string[] = []

  for (const file of collectFiles(adminViewsRoot, '.vue')) {
    const content = readFileSync(file, 'utf8')
    if (/\badmin-page-shell\b/u.test(content)) {
      violations.push(path.relative(adminViewsRoot, file))
    }
  }

  assert.deepEqual(violations, [])
})

test('src/lib modules never import from src/features', () => {
  const libRoot = path.resolve(import.meta.dirname, '..', 'src', 'lib')
  const violations: string[] = []

  for (const file of collectFiles(libRoot, '.ts')) {
    const content = readFileSync(file, 'utf8')
    if (/from\s+['"](?:@\/features\/|\.\.\/features\/)/u.test(content)) {
      violations.push(path.relative(libRoot, file))
    }
  }

  assert.deepEqual(violations, [])
})

test('shared infrastructure utilities are imported from src/lib rather than features/studio or features/canvas', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const violations: string[] = []
  const sharedSymbols = [
    'apiErrorMessage',
    'isRetryableApiError',
    'getJob',
    'watchJob',
    'uploadFileToOss',
    'JobFailureError',
    'isJobWatchAbortedError',
  ]
  const importRegex = new RegExp(
    `import\\s+\\{[^}]*\\b(?:${sharedSymbols.join('|')})\\b[^}]*\\}\\s+from\\s+['"](?:@\\/features\\/(?:studio|canvas)\\/api|\\.\\.\\/api)['"]`,
    'u',
  )

  for (const ext of ['.ts', '.vue']) {
    for (const file of collectFiles(srcRoot, ext)) {
      const content = readFileSync(file, 'utf8')
      if (importRegex.test(content)) {
        violations.push(path.relative(srcRoot, file))
      }
    }
  }

  assert.deepEqual(violations, [])
})

test('AuthView and non-project modules do not import features/studio/api', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const restrictedDirs = [
    path.join(srcRoot, 'views'),
    path.join(srcRoot, 'features', 'assets'),
    path.join(srcRoot, 'features', 'canvas'),
    path.join(srcRoot, 'features', 'account'),
    path.join(srcRoot, 'features', 'admin'),
  ]
  const violations: string[] = []

  for (const dir of restrictedDirs) {
    for (const ext of ['.ts', '.vue']) {
      for (const file of collectFiles(dir, ext)) {
        const content = readFileSync(file, 'utf8')
        if (/from\s+['"]@\/features\/studio\/api['"]/u.test(content)) {
          violations.push(path.relative(srcRoot, file))
        }
      }
    }
  }

  assert.deepEqual(violations, [])
})
