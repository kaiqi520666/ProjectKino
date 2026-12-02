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

test('no Vue component outside UiInput.vue bypasses UiInput with raw ui-input class bindings', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const violations: string[] = []

  for (const file of collectFiles(srcRoot, '.vue')) {
    if (path.basename(file) === 'UiInput.vue') continue
    const templateAndScript = stripStyleBlocks(readFileSync(file, 'utf8'))
    if (/\bui-input\b/u.test(templateAndScript)) {
      violations.push(path.relative(srcRoot, file))
    }
  }

  assert.deepEqual(violations, [])
})

test('WorkspaceLayout does not eagerly import admin.css or admin API for non-admin users', () => {
  const layoutPath = path.resolve(import.meta.dirname, '..', 'src', 'layouts', 'WorkspaceLayout.vue')
  const content = readFileSync(layoutPath, 'utf8')
  assert.ok(!content.includes('styles/admin.css'))
  assert.ok(!/from\s+['"]@\/features\/admin\/api['"]/u.test(content))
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

test('src/lib and src/stores modules never import from src/features', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const violations: string[] = []

  for (const baseDir of [path.join(srcRoot, 'lib'), path.join(srcRoot, 'stores')]) {
    for (const file of collectFiles(baseDir, '.ts')) {
      const content = readFileSync(file, 'utf8')
      if (/from\s+['"](?:@\/features\/|\.\.\/features\/)/u.test(content)) {
        violations.push(path.relative(srcRoot, file))
      }
    }
  }

  assert.deepEqual(violations, [])
})

test('components/ui primitives never import from features/', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const uiRoot = path.join(srcRoot, 'components', 'ui')
  const violations: string[] = []

  for (const ext of ['.ts', '.vue']) {
    for (const file of collectFiles(uiRoot, ext)) {
      const content = readFileSync(file, 'utf8')
      if (/from\s+['"](?:@\/features\/|\.\.\/\.\.\/features\/)/u.test(content)) {
        violations.push(path.relative(srcRoot, file))
      }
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
  const absImportRegex = new RegExp(
    `import\\s+\\{[^}]*\\b(?:${sharedSymbols.join('|')})\\b[^}]*\\}\\s+from\\s+['"]@\\/features\\/(?:studio|canvas)\\/api['"]`,
    'u',
  )
  const relImportRegex = new RegExp(
    `import\\s+\\{[^}]*\\b(?:${sharedSymbols.join('|')})\\b[^}]*\\}\\s+from\\s+['"]\\.\\.?\\/api['"]`,
    'u',
  )

  for (const ext of ['.ts', '.vue']) {
    for (const file of collectFiles(srcRoot, ext)) {
      const relPath = path.relative(srcRoot, file).replace(/\\/g, '/')
      const content = readFileSync(file, 'utf8')
      const inStudioOrCanvas = relPath.startsWith('features/studio/') || relPath.startsWith('features/canvas/')
      if (absImportRegex.test(content) || (inStudioOrCanvas && relImportRegex.test(content))) {
        violations.push(relPath)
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

test('features never import another feature composables directory', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const featuresRoot = path.join(srcRoot, 'features')
  const violations: string[] = []

  for (const ext of ['.ts', '.vue']) {
    for (const file of collectFiles(srcRoot, ext)) {
      const relPath = path.relative(srcRoot, file).replace(/\\/g, '/')
      const ownerMatch = relPath.match(/^features\/([^/]+)\//u)
      const ownerFeature = ownerMatch?.[1] ?? null
      const content = readFileSync(file, 'utf8')
      const matches = content.matchAll(/from\s+['"]@\/features\/([^/]+)\/composables\//gu)
      for (const match of matches) {
        if (match[1] !== ownerFeature) {
          violations.push(`${relPath} -> features/${match[1]}/composables`)
        }
      }
    }
  }

  assert.ok(featuresRoot.length > 0)
  assert.deepEqual(violations, [])
})

test('source files use createClientId helper instead of bare crypto.randomUUID()', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const violations: string[] = []

  for (const ext of ['.ts', '.vue']) {
    for (const file of collectFiles(srcRoot, ext)) {
      const relPath = path.relative(srcRoot, file).replace(/\\/g, '/')
      if (relPath === 'lib/http.ts') continue
      const content = readFileSync(file, 'utf8')
      if (/\bcrypto\.randomUUID\s*\(/u.test(content)) {
        violations.push(relPath)
      }
    }
  }

  assert.deepEqual(violations, [])
})

test('source files do not call native window.confirm', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const violations: string[] = []

  for (const ext of ['.ts', '.vue']) {
    for (const file of collectFiles(srcRoot, ext)) {
      const content = readFileSync(file, 'utf8')
      if (/\bwindow\.confirm\s*\(/u.test(content)) {
        violations.push(path.relative(srcRoot, file))
      }
    }
  }

  assert.deepEqual(violations, [])
})

test('stylesheets and SFCs do not rely on body:has() z-index overrides', () => {
  const srcRoot = path.resolve(import.meta.dirname, '..', 'src')
  const violations: string[] = []

  for (const ext of ['.css', '.vue']) {
    for (const file of collectFiles(srcRoot, ext)) {
      const content = readFileSync(file, 'utf8')
      if (/body:has\s*\(/u.test(content)) {
        violations.push(path.relative(srcRoot, file))
      }
    }
  }

  assert.deepEqual(violations, [])
})
