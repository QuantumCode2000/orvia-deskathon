import type { CommandResult, Page, ResultView, WorkState } from './types'

export function workStatus(result: CommandResult): WorkState['status'] {
  if (result.task?.status === 'cancelled' || result.interpreter?.outcome === 'cancel') return 'cancelled'
  if (result.task?.status === 'paused') return 'paused'
  if (result.task?.status === 'failed') return 'error'
  if (result.task?.status === 'waiting' || result.clarification) return 'question'
  return result.interpreter?.outcome === 'unsupported' ? 'unsupported' : 'done'
}

export const destinationPages: Record<ResultView['page'], Page> = {
  inventory: 'Inventario',
  sales: 'Ventas',
  audit: 'Auditoría',
  company: 'Empresa',
  live: 'Resumen',
}

export function createdProducts(result: CommandResult) {
  if (!result.tasks?.length || workStatus(result) !== 'done') return
  const products = []
  for (const task of result.tasks) {
    if (task.operation !== 'create' || !task.result.product) return
    products.push({ task, item: task.result.product })
  }
  return products
}

export function resultView(result: CommandResult, modules: string[]): ResultView | undefined {
  if (workStatus(result) !== 'done') return
  let view = result.view
  // Previous sessions may already contain a confirmed entity or a saved report.
  if (!view && createdProducts(result)) view = { page: 'inventory', filter: 'all' }
  if (!view && result.sale) view = { page: 'sales', filter: 'receipt', saleId: result.sale.id }
  if (!view && result.salesReport) view = { page: 'sales', filter: 'report' }
  if (!view && result.purchase)
    view = { page: 'inventory', filter: 'product', productId: result.purchase.productId }
  if (!view && result.product)
    view = { page: 'inventory', filter: 'product', productId: result.product.id }
  if (!view || !Object.hasOwn(destinationPages, view.page)) return
  if (view.page === 'inventory' && !modules.includes('inventory')) return
  if (view.page === 'audit' && !modules.includes('audit')) return
  if (view.page === 'sales') {
    if (!modules.includes('sales')) return
    if (view.filter === 'report' && (!modules.includes('finance') || !result.salesReport)) return
    if (view.filter === 'receipt' && !modules.includes('receipts')) return
  }
  return view
}

export function destinationLabel(view: ResultView): string {
  if (view.page === 'inventory') {
    if (view.filter === 'product') return 'Ver producto'
    if (view.filter === 'reorder') return 'Ver productos por reponer'
    return 'Abrir inventario'
  }
  if (view.page === 'sales' && view.filter === 'report') return 'Abrir informe'
  return (
    'Abrir ' +
    (view.page === 'live' ? 'En vivo' : destinationPages[view.page].toLocaleLowerCase('es'))
  )
}
