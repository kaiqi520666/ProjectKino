const FORMULA_TRIGGER_RE = /^[\t\r]*[=+\-@]/u
const SAFE_NUMERIC_RE = /^[+-]?\d+(?:\.\d+)?$/u

/**
 * 转义单个 CSV 单元格：
 * 1. 折叠换行，防止破坏行结构；
 * 2. 对以 `=`、`+`、`-`、`@`、`\t`、`\r` 开头且非纯数字/单独占位符 `-` 的内容加单引号前缀，
 *    中和 Excel / WPS / Sheets 的公式注入风险；
 * 3. 包含逗号或双引号时按 RFC 4180 加双引号包裹并双写内部引号。
 */
export function escapeCsvCell(value: string): string {
  const collapsed = value.replace(/\r?\n/gu, ' ')
  let safe = collapsed
  if (
    safe.length > 0
    && safe !== '-'
    && !SAFE_NUMERIC_RE.test(safe)
    && (FORMULA_TRIGGER_RE.test(safe) || safe.startsWith('\t') || safe.startsWith('\r'))
  ) {
    safe = `'${safe}`
  }
  if (/[",]/u.test(safe)) {
    return `"${safe.replace(/"/gu, '""')}"`
  }
  return safe
}
