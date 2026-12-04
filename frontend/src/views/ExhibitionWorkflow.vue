<template>
  <section class="page" data-module="exhibition-workflow">
    <header class="page-head">
      <div>
        <h2>开展与布展回执</h2>
        <p class="page-desc">
          按单件藏品核对到场、签收与承保：只有已到展且签发时承保有效的藏品才进入布展名单。
          保险改批只写新批单，已签发回执的原展位与承保明细保持不变。
        </p>
      </div>
      <div class="page-actions">
        <label class="filter-item">
          <span>展览名称</span>
          <input v-model="exhibitName" data-testid="exhibit-name" placeholder="按展览名称检索" />
        </label>
        <button class="btn" type="button" data-testid="workflow-reload" @click="reload">刷新</button>
      </div>
    </header>

    <p v-if="errorMessage" role="alert" class="error-text">{{ errorMessage }}</p>
    <p v-if="state === 'loading'" role="status">正在读取开展与承保数据…</p>

    <template v-if="state === 'ready'">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">展品总数</span>
          <strong class="stat-value">{{ items.length }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">已到展</span>
          <strong class="stat-value">{{ items.filter((item) => item.已到展).length }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">可签发回执</span>
          <strong class="stat-value">{{ items.filter((item) => item.可签发回执).length }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">已签发回执</span>
          <strong class="stat-value">{{ receiptCount }}</strong>
        </article>
      </div>

      <section style="margin-bottom: 24px;">
        <h3>展品到场与承保</h3>
        <div class="table-scroll"><table class="data-table">
          <thead>
            <tr>
              <th>藏品编号</th><th>藏品名称</th><th>展位</th><th>到场状态</th>
              <th>签收时间</th><th>当前承保</th><th>有效保单</th><th>已签发回执</th><th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in items" :key="item.id" :data-testid="`item-${item.id}`">
              <td>{{ item.藏品编号 }}</td>
              <td>{{ item.藏品名称 }}</td>
              <td>{{ item.展位 || '—' }}</td>
              <td>{{ item.到场状态 }}</td>
              <td>{{ item.签收时间 || '—' }}</td>
              <td>
                <span :class="['tag', item.当前承保?.承保有效 ? 'tag-ok' : 'tag-bad']">
                  {{ item.当前承保?.承保有效 ? '承保有效' : '承保无效' }}
                </span>
              </td>
              <td>{{ item.当前承保?.采用保单编号 ?? '—' }}</td>
              <td>
                <button
                  v-for="receipt in item.布展回执"
                  :key="receipt.回执编号"
                  class="link"
                  type="button"
                  :data-testid="`receipt-${receipt.回执编号}`"
                  @click="openReceipt(receipt.回执编号)"
                >{{ receipt.回执编号 }}</button>
                <span v-if="!item.布展回执.length">—</span>
              </td>
              <td class="row-actions">
                <button
                  class="link"
                  type="button"
                  :data-testid="`issue-${item.藏品编号}`"
                  :disabled="!item.可签发回执 || item.布展回执.length > 0"
                  @click="issueReceipt(item)"
                >签发回执</button>
              </td>
            </tr>
            <tr v-if="!items.length">
              <td colspan="9" class="empty-state">暂无展品布展记录</td>
            </tr>
          </tbody>
        </table></div>
      </section>

      <section style="margin-bottom: 24px;">
        <h3>保险改批与安装组签回（同时提交）</h3>
        <form class="filter-bar" @submit.prevent="submitEndorsementWithSignback">
          <label class="filter-item">
            <span>旧引导单号</span>
            <input v-model="form.guideCode" data-testid="form-guide" placeholder="如 YD-2026-0002" />
          </label>
          <label class="filter-item">
            <span>来源回执编号</span>
            <input v-model="form.sourceReceipt" data-testid="form-source-receipt" placeholder="办批单时读取的回执" />
          </label>
          <label class="filter-item">
            <span>批改藏品</span>
            <input v-model="form.artifactCodes" data-testid="form-artifacts" placeholder="多个编号用、分隔" />
          </label>
          <label class="filter-item">
            <span>新保险金额（留空则不变）</span>
            <input v-model="form.amount" data-testid="form-amount" inputmode="decimal" />
          </label>
          <label class="filter-item">
            <span>新保险期限</span>
            <input v-model="form.period" data-testid="form-period" placeholder="如 2026-07-15至2027-01-15" />
          </label>
          <label class="filter-item">
            <span>签收结果</span>
            <select v-model="form.signResult" data-testid="form-sign-result">
              <option value="相符">相符</option>
              <option value="不符">不符</option>
            </select>
          </label>
          <button class="btn primary" type="submit" data-testid="form-submit" :disabled="submitting">
            {{ submitting ? '提交中…' : '同时提交批单与签回' }}
          </button>
        </form>
        <p class="muted" style="font-size: 12px;">
          提交失败时批单与签回都不会生效；一条批单可以同时覆盖多件藏品，各自记录新保额与新险期。
        </p>
      </section>

      <section v-if="guide" style="margin-bottom: 24px;">
        <h3>引导单 {{ guide.引导单号 }}（{{ guide.藏品名称 }}）</h3>
        <div class="stat-row">
          <article class="stat-card">
            <span class="stat-label">引导单状态</span>
            <strong class="stat-value" style="font-size: 18px">{{ guide.status }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">签收结果</span>
            <strong class="stat-value" style="font-size: 18px">{{ guide.签收结果 || '—' }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">当前有效承保</span>
            <strong class="stat-value" style="font-size: 18px">
              {{ guide.当前承保?.承保有效 ? `保单 ${guide.当前承保.采用保单编号}` : '无' }}
            </strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">后续布展凭据</span>
            <strong class="stat-value" style="font-size: 18px">
              {{ guide.布展凭据?.['凭据编号'] ?? '—' }}
            </strong>
          </article>
        </div>
        <p class="muted" style="font-size: 12px;">
          旧引导单、签收结果与当前有效承保始终一起展示；已签发回执仍然可以按回执编号调阅。
        </p>
      </section>

      <section>
        <h3>回执与批单核对</h3>
        <div class="table-scroll"><table class="data-table">
          <thead>
            <tr>
              <th>藏品编号</th><th>已到展</th><th>已签发回执</th><th>签发时保单</th>
              <th>原展位</th><th>签发时承保金额</th><th>当前保单</th><th>当前有效</th><th>单项核对</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in audits" :key="row.展品id" :data-testid="`audit-${row.展品id}`">
              <td>{{ row.藏品编号 }}</td>
              <td>{{ row.已到展 ? '是' : '否' }}</td>
              <td>{{ (row.已签发回执 as ExhibitionReceipt[]).map((r) => r.回执编号).join('、') || '—' }}</td>
              <td>{{ (row.已签发回执 as ExhibitionReceipt[]).map((r) => r.保单编号).join('、') || '—' }}</td>
              <td>{{ (row.已签发回执 as ExhibitionReceipt[]).map((r) => r.原展位).join('、') || '—' }}</td>
              <td>{{ (row.已签发回执 as ExhibitionReceipt[]).map((r) => r.承保明细?.保险金额 ?? '—').join('、') }}</td>
              <td>{{ (row.当前承保 as CoverageResult)?.采用保单编号 ?? '—' }}</td>
              <td>
                <span :class="['tag', (row.当前承保 as CoverageResult)?.承保有效 ? 'tag-ok' : 'tag-bad']">
                  {{ (row.当前承保 as CoverageResult)?.承保有效 ? '有效' : '无效' }}
                </span>
              </td>
              <td>
                <span v-for="check in (row.回执批单核对 as Record<string, unknown>[])" :key="String(check.批单号)"
                      :class="['tag', check.快照一致 ? 'tag-ok' : 'tag-bad']" style="margin-right: 6px;">
                  {{ check.批单号 }} {{ check.快照一致 ? '快照一致' : '快照不一致' }}
                </span>
                <span v-if="!(row.回执批单核对 as Record<string, unknown>[]).length">—</span>
              </td>
            </tr>
            <tr v-if="!audits.length">
              <td colspan="9" class="empty-state">暂无可核对数据</td>
            </tr>
          </tbody>
        </table></div>
      </section>
    </template>

    <div v-if="receipt" class="modal-backdrop" data-testid="receipt-modal">
      <div class="modal">
        <h3>布展回执 {{ receipt.回执编号 }}</h3>
        <dl class="dag-detail">
          <dt>原展位</dt><dd>{{ receipt.原展位 }}</dd>
          <dt>签发时间</dt><dd>{{ receipt.签发时间 }}</dd>
          <dt>保单编号</dt><dd>{{ receipt.保单编号 }}</dd>
          <dt>保险公司</dt><dd>{{ receipt.保险公司 }}</dd>
          <dt>保险金额</dt><dd>{{ receipt.保险金额 }}</dd>
          <dt>保险期限</dt><dd>{{ receipt.保险期限 }}</dd>
        </dl>
        <pre class="receipt-json">{{ JSON.stringify(receipt.承保明细, null, 2) }}</pre>
        <div class="page-actions">
          <button class="btn" type="button" data-testid="receipt-close" @click="receipt = null">关闭</button>
        </div>
      </div>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { request } from '@/api/client'
import {
  loadCoverageAudit,
  loadGuide,
  listExhibitItems,
  loadReceipt,
  signbackWithEndorsement,
} from '@/api/exhibition'
import type { CoverageAuditRow, CoverageResult, ExhibitionItem, ExhibitionReceipt, GuideDetail } from '@/api/exhibition'

const exhibitName = ref('商周青铜器精品展')
const items = ref<ExhibitionItem[]>([])
const audits = ref<CoverageAuditRow[]>([])
const guide = ref<GuideDetail | null>(null)
const receipt = ref<ExhibitionReceipt | null>(null)
const state = ref<'loading' | 'ready' | 'error'>('loading')
const errorMessage = ref('')
const submitting = ref(false)
const form = ref({
  guideCode: 'YD-2026-0002',
  sourceReceipt: 'BZ-2026-0001',
  artifactCodes: 'ARTI-0001、ARTI-0006',
  amount: '800000',
  period: '2026-07-15至2027-01-15',
  signResult: '相符',
})

const receiptCount = computed(() =>
  items.value.reduce((total, item) => total + item.布展回执.length, 0))

async function reload() {
  state.value = 'loading'
  errorMessage.value = ''
  try {
    items.value = await listExhibitItems(exhibitName.value)
    audits.value = await loadCoverageAudit({ exhibitName: exhibitName.value })
    if (form.value.guideCode.trim()) {
      try {
        guide.value = await loadGuide(form.value.guideCode.trim())
      } catch {
        guide.value = null
      }
    }
    state.value = 'ready'
  } catch (error) {
    state.value = 'error'
    errorMessage.value = error instanceof Error ? error.message : '读取失败'
  }
}

async function openReceipt(receiptCode: string) {
  try {
    receipt.value = await loadReceipt(receiptCode)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回执读取失败'
  }
}

async function issueReceipt(item: ExhibitionItem) {
  errorMessage.value = ''
  try {
    const response = await request('/api/exhibition/receipts', {
      method: 'POST',
      body: JSON.stringify({ values: { 藏品编号: item.藏品编号, 展览名称: exhibitName.value } }),
    })
    const result = await response.json()
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '签发回执失败'
  }
}

async function submitEndorsementWithSignback() {
  submitting.value = true
  errorMessage.value = ''
  try {
    const codes = form.value.artifactCodes
      .split(/[、,，\s]+/)
      .map((code) => code.trim())
      .filter(Boolean)
    const values: Record<string, unknown> = {
      引导单号: form.value.guideCode.trim(),
      签收结果: form.value.signResult,
    }
    if (form.value.sourceReceipt.trim()) values.来源回执 = form.value.sourceReceipt.trim()
    const amount = form.value.amount.trim()
    const period = form.value.period.trim()
    values.明细 = codes.map((code) => ({
      藏品编号: code,
      新保险金额: amount ? Number(amount) : undefined,
      新保险期限: period || undefined,
    }))
    const result = await signbackWithEndorsement(values)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '同时提交失败'
  } finally {
    submitting.value = false
  }
}

onMounted(reload)
</script>
