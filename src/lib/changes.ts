const money = new Intl.NumberFormat('es-BO', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const units = new Intl.NumberFormat('es-BO')

export function formatChange(field: string, value: number | string | null) {
  if (typeof value !== 'number') return value ?? '—'
  return /precio|costo/i.test(field) ? 'Bs ' + money.format(value) : units.format(value)
}
