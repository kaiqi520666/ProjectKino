export function resolvePostLoginTarget(rawNext: unknown): string {
  const next = typeof rawNext === 'string' ? rawNext.trim() : ''
  if (!next || !next.startsWith('/') || next.startsWith('//')) {
    return '/workspace'
  }
  const pathname = next.split(/[?#]/, 1)[0] || '/'
  if (pathname === '/' || pathname === '/login' || pathname === '/register') {
    return '/workspace'
  }
  return next
}
