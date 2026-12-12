export type Page = 'Resumen' | 'Ventas' | 'Inventario' | 'Auditoría' | 'Empresa'
export interface User {
  id: string
  name: string
  role: string
}
export interface Company {
  id: string
  name: string
  role: string
}
export interface Session {
  demoId?: string
  user: User
  companies: Company[]
  ai: { enabled: boolean; model: string }
}
export interface Product {
  id: string
  name: string
  sku: string
  category: string
  stock: number
  price: number
  cost: number
  minStock: number
}
export type CatalogItem = Pick<Product, 'name'> &
  Partial<Pick<Product, 'stock' | 'price' | 'cost' | 'category' | 'sku'>>
export interface Sale {
  id: string
  number: string
  product: string
  quantity: number
  unitPrice: number
  total: number
  cost: number
  createdAt: string
}
export interface Purchase {
  id: string
  productId: string
  sku: string
  product: string
  createdAt: string
  quantity: number
  packCount: number
  packSize: number
  packName: string
  warehouse: string
  unitCost: number
  total: number
  previousStock: number
  stock: number
  previousCost: number
  averageCost: number
}
export interface TaskSummary {
  id: string
  version: number
  status: 'waiting' | 'paused' | 'completed' | 'cancelled' | 'failed' | 'prepared' | 'running' | 'verifying'
  title: string
  question?: string
  missing?: string
  summary?: string
}
export type TaskCommand = {
  taskId: string
  taskVersion: number
  taskAction: 'answer' | 'resume' | 'cancel' | 'pause'
}
export type ChatCommand = Partial<TaskCommand> & {
  text: string
  requestId: string
  clarification?: CommandResult['clarification']
  previousReportId?: string
  recentIds?: string[]
}
export interface EventRecord {
  id: string
  title: string
  detail: string
  kind: 'sale' | 'inventory' | 'finance' | 'query' | 'product' | 'configuration'
  agent: string
  createdAt: string
  steps: string[]
  saleId?: string | null
}
export interface Dashboard {
  products: Product[]
  sales: Sale[]
  activity: EventRecord[]
  currency: string
  modules: string[]
}
export interface CommandResult {
  task?: TaskSummary
  pendingTasks?: TaskSummary[]
  purchase?: Purchase
  catalogDraft?: { items: CatalogItem[]; missing: string[] }
  activityTrace?: WorkEvent[]
  tasks?: { requestId: string; agent: string; worker?: string; operation: string; text: string; result: CommandResult }[]
  protectedProducts?: string[]
  workReport?: { count: number; changes: { sku: string; product: string; field: string; before: string | number | null; after: string | number | null }[] }
  message: string
  view?: ResultView
  product?: Product
  steps: string[]
  sale?: Sale
  salesReport?: SalesReport
  actions?: { label: string; text: string }[]
  priceAnalysis?: {
    currency: 'BOB'
    rows: (Pick<Product, 'id' | 'sku' | 'name' | 'price' | 'cost' | 'stock'> & {
      unitProfit: number
      marginPct: number | null
    })[]
    stockRevenue: number
    stockCost: number
    stockProfit: number
    stockMarginPct: number | null
  }
  warehouses?: {
    name: string
    total: number
    balances: { sku: string; product: string; quantity: number }[]
  }[]
  clarification?: {
    original: string
    question: string
    missing?: string
    proposalId?: string
    productDraft?: Partial<Pick<Product, 'name' | 'sku' | 'category' | 'stock' | 'minStock'> & {
      price: number | string
      cost: number | string
    }>
  }
  interpreter?: { source: 'openrouter' | 'local'; model?: string; outcome?: 'unsupported' | 'chat' | 'cancel' | 'help' }
}
export type ResultView =
  | { page: 'inventory'; filter: 'all' | 'reorder' }
  | { page: 'inventory'; filter: 'product'; productId: string }
  | { page: 'sales'; filter?: undefined }
  | { page: 'sales'; filter: 'receipt'; saleId: string }
  | { page: 'sales'; filter: 'report' }
  | { page: 'company' | 'audit' | 'live' }

export interface SelectedResult {
  view: ResultView
  result: CommandResult
  requestId: string
  revision: number
}
export interface SalesReport {
  scope: 'today' | 'all'
  asOf: string
  date: string
  count: number
  revenue: number
  cost: number
  profit: number
  historicalRevenue: number
  pageSize: number
  rows: Sale[]
}
export interface WorkEvent {
  agent: string
  label: string
  task?: {
    worker: string
    text: string
    tool?: string
    fromAgent?: string
    toAgent?: string
    phase: 'assigned' | 'planning' | 'ready' | 'waiting' | 'running' | 'delivered'
  }
}
export interface WorkState {
  id: string
  text: string
  status: 'running' | 'done' | 'question' | 'error' | 'unsupported' | 'paused' | 'cancelled'
  events: WorkEvent[]
  result?: CommandResult
  error?: string
}
