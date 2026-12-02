/**
 * Dates in Bygone are stored as plain "YYYY-MM-DD" text so an unknown or
 * partial day never silently becomes a real date. Parsing mirrors the legacy
 * client: anything that is not a valid calendar day returns null.
 */
export function parseLifeDate(value: string | null | undefined): Date | null {
  if (!value) return null
  const datePart = String(value).trim().split(' ')[0].replace(/\./g, '-').replace(/:/g, '-')
  const full = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(datePart)
  if (!full) return null
  const year = Number(full[1])
  const month = Number(full[2])
  const day = Number(full[3])
  const date = new Date(year, month - 1, day)
  if (date.getFullYear() !== year || date.getMonth() !== month - 1 || date.getDate() !== day) return null
  return date
}

export function formatLifeDate(date: Date): string {
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return date.getFullYear() + '-' + month + '-' + day
}

export function dayMs(): number {
  return 86400000
}
