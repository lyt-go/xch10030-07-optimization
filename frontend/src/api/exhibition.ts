import { request } from './client'
import type { ActionResult } from '@/data/types'

export type ExhibitionReceipt = {
  回执编号: string
  原展位: string
  保单编号: number
  承保明细: Record<string, string | number> | null
  签发时间: string
  [key: string]: unknown
}

export type ExhibitionItem = {
  展品id?: number
  id: number
  藏品编号: string
  藏品名称: string
  展位: string
  到场状态: string
  到场时间: string
  签收时间: string
  布展时间: string
  回执编号: string
  已到展: boolean
  可签发回执: boolean
  当前承保: CoverageResult
  引导单: Record<string, unknown> | null
  布展回执: ExhibitionReceipt[]
  [key: string]: unknown
}

export type CoverageResult = {
  承保有效: boolean
  采用保单编号: number | null
  承保明细: Record<string, string | number> | null
  核验明细: Record<string, unknown>[]
  原因?: string
}

export type GuideDetail = {
  引导单号: string
  展览名称: string
  藏品编号: string
  藏品名称: string
  展位: string
  签收结果: string
  签收相符: boolean
  当前承保: CoverageResult | null
  布展凭据: Record<string, unknown> | null
  布展回执: ExhibitionReceipt[]
  [key: string]: unknown
}

export type CoverageAuditRow = {
  展品id: number
  藏品编号: string
  藏品名称: string
  展览名称: string
  [key: string]: unknown
}

export async function listExhibitItems(exhibitName?: string): Promise<ExhibitionItem[]> {
  const query = exhibitName ? `?exhibit_name=${encodeURIComponent(exhibitName)}` : ''
  const response = await request(`/api/exhibition/items${query}`)
  if (!response.ok) throw new Error('展品布展记录读取失败')
  return (await response.json()).items as ExhibitionItem[]
}

export async function loadGuide(guideRef: string): Promise<GuideDetail> {
  const response = await request(`/api/exhibition/guides/${encodeURIComponent(guideRef)}`)
  if (!response.ok) throw new Error(`引导单 ${guideRef} 读取失败`)
  return (await response.json()) as GuideDetail
}

export async function loadReceipt(receiptRef: string): Promise<ExhibitionReceipt> {
  const response = await request(`/api/exhibition/receipts/${encodeURIComponent(receiptRef)}`)
  if (!response.ok) throw new Error(`回执 ${receiptRef} 读取失败`)
  return (await response.json()) as ExhibitionReceipt
}

export async function loadCoverageAudit(params: { artifactCode?: string; exhibitName?: string } = {}): Promise<CoverageAuditRow[]> {
  const query = new URLSearchParams()
  if (params.artifactCode) query.set('artifact_code', params.artifactCode)
  if (params.exhibitName) query.set('exhibit_name', params.exhibitName)
  const response = await request(`/api/exhibition/coverage-audit?${query}`)
  if (!response.ok) throw new Error('回执与批单核对数据读取失败')
  return (await response.json()).items as CoverageAuditRow[]
}

export async function signbackWithEndorsement(values: Record<string, unknown>): Promise<ActionResult & { payload?: Record<string, unknown> }> {
  const response = await request('/api/exhibition/endorsements/signback', {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}
