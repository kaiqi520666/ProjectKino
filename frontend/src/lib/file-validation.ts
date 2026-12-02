export function validateFile(
  file: { name: string; size: number; type?: string },
  extensions: readonly string[],
  maxBytes: number,
  allowedMimeTypes?: readonly string[],
): string | null {
  if (!file.size) return '文件为空，请重新选择'
  if (file.size > maxBytes) return `文件不能超过 ${maxBytes / 1024 / 1024} MB`
  if (!extensions.some((extension) => file.name.toLowerCase().endsWith(extension.toLowerCase()))) {
    return `请选择 ${extensions.join('、')} 格式的文件`
  }
  const mime = (file.type || '').trim().toLowerCase().split(';', 1)[0]?.trim() ?? ''
  if (mime === 'image/svg+xml') {
    return '不支持 SVG 图片格式'
  }
  if (
    allowedMimeTypes?.length
    && mime
    && !allowedMimeTypes.some((allowed) => allowed.toLowerCase() === mime)
  ) {
    return `不支持该文件类型（${mime}）`
  }
  return null
}
