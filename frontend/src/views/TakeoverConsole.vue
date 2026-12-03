<template>
  <section class="page takeover-page">
    <header class="page-head">
      <div>
        <h2>人工接管台</h2>
        <p class="page-desc">
          模型给不出有效候选（服务失败、类别为空、回包中断）时生成不可归类凭据，
          专员领取后离线复核；迟到模型回包只登记不覆盖，一笔案例只保留一个可用于纠错的分类。
        </p>
      </div>
    </header>

    <!-- 一、给原文发预测 -->
    <article class="panel">
      <h3 class="panel-title">一、给原文发预测</h3>
      <form class="predict-form" @submit.prevent="submitPredict">
        <label class="form-field">
          <span>案例编号 *</span>
          <input v-model="predictForm.case_id" data-testid="predict-case-id" required placeholder="如 CASE-2026-001" />
        </label>
        <label class="form-field grow">
          <span>原文文本</span>
          <input v-model="predictForm.text" data-testid="predict-text" placeholder="粘贴无法归类的原文；含“中断/无法归类/服务失败”可自动判定" />
        </label>
        <label class="form-field">
          <span>回包形态</span>
          <select v-model="predictForm.mode" data-testid="predict-mode">
            <option :value="null">自动判定</option>
            <option value="normal">正常候选</option>
            <option value="service_failure">服务失败</option>
            <option value="empty_category">类别为空</option>
            <option value="interrupted">回包中断</option>
          </select>
        </label>
        <label class="form-field">
          <span>指定候选（可选）</span>
          <input v-model="predictForm.force_category" data-testid="predict-force-category" placeholder="正常候选时强制类别" />
        </label>
        <button class="btn primary" data-testid="predict-submit" type="submit" :disabled="predicting">
          {{ predicting ? '推理中…' : '发起预测' }}
        </button>
      </form>
      <p v-if="predictMessage" class="result-line" :class="predictOk ? 'ok-text' : 'error-text'" data-testid="predict-result">
        {{ predictMessage }}
      </p>
    </article>

    <!-- 二、凭据待办 -->
    <article class="panel">
      <div class="panel-head">
        <h3 class="panel-title">二、不可归类凭据待办</h3>
        <div class="tab-row" data-testid="status-tabs">
          <button
            v-for="tab in tabs"
            :key="tab.value"
            class="tab"
            type="button"
            :class="{ active: activeTab === tab.value }"
            @click="activeTab = tab.value"
          >
            {{ tab.label }}（{{ tab.count }}）
          </button>
        </div>
      </div>

      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">待处理（等待接管）</span>
          <strong class="stat-value">{{ countOf('待处理') }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">专员已领取</span>
          <strong class="stat-value">{{ countOf('已领取') }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">已有有效分类</span>
          <strong class="stat-value">{{ countOf('已接管决定') + countOf('已交回纠错') }}</strong>
        </article>
      </div>

      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr>
            <th>凭据编号</th><th>案例编号</th><th>回包形态</th><th>无有效候选原因</th>
            <th>推理尝试号</th><th>待办状态</th><th>领取人/时间</th><th>有效分类</th><th>纠错凭证</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="row in filteredVouchers" :key="String(row.id)" :data-status="String(row.status)" :data-testid="`voucher-row-${row.id}`">
            <td>{{ row.登记编号 }}</td>
            <td>{{ row.案例编号 }}</td>
            <td><span class="badge" :class="badgeClass(row.回包状态)">{{ row.回包状态 }}</span></td>
            <td class="reason-cell">{{ row.失败原因 || '—' }}</td>
            <td><code>{{ row.推理尝试号 }}</code></td>
            <td>{{ row.待办状态 }}</td>
            <td>
              <template v-if="row.领取人">{{ row.领取人 }}<br /><span class="muted">{{ row.领取时间 }}</span></template>
              <span v-else class="muted">未领取</span>
            </td>
            <td>
              <template v-if="row.决定类别">
                <strong>{{ row.决定类别 }}</strong><br />
                <span class="muted">{{ row.决定来源 }} · {{ row.决定时间 }}</span>
              </template>
              <span v-else class="muted">—</span>
            </td>
            <td>{{ row.反馈登记编号 || '—' }}</td>
            <td class="row-actions">
              <button v-if="row.status === '待处理'" class="link" type="button" data-testid="btn-claim" @click="openClaim(row)">领取</button>
              <button v-if="row.status === '已领取'" class="link" type="button" data-testid="btn-decision" @click="openDecision(row)">离线决定</button>
              <button v-if="row.status === '待处理' || row.status === '已领取'" class="link" type="button" data-testid="btn-late" @click="openLate(row)">迟到回包</button>
              <button v-if="row.status === '已接管决定'" class="link" type="button" data-testid="btn-handback" @click="handbackRow(row)">交回纠错</button>
              <button class="link" type="button" data-testid="btn-trace" @click="openTrace(row)">回查链路</button>
            </td>
          </tr>
          <tr v-if="!filteredVouchers.length">
            <td colspan="10" class="empty-state">当前状态下暂无凭据</td>
          </tr>
        </tbody>
      </table></div>
    </article>

    <!-- 三、按推理尝试号回查 -->
    <article class="panel">
      <h3 class="panel-title">三、按推理尝试号回查模型原回执</h3>
      <form class="lookup-form" @submit.prevent="lookupAttempt">
        <input v-model="attemptNo" data-testid="attempt-input" placeholder="如 CASE-X002#ATT-1（人工领取后的迟到回包同样可查）" required />
        <button class="btn" data-testid="attempt-submit" type="submit">回查</button>
      </form>
      <div v-if="attemptReceipt" class="receipt-box" data-testid="attempt-result">
        <p><strong>{{ attemptReceipt.回执编号 }}</strong> · <code>{{ attemptReceipt.推理尝试号 }}</code></p>
        <p>回包状态：{{ attemptReceipt.回包状态 }} ｜ 候选：{{ attemptReceipt.候选类别 || '（空）' }} ｜ 采纳：{{ attemptReceipt.是否采纳 }}</p>
        <pre class="raw-box">{{ prettyRaw(attemptReceipt.原始回执) }}</pre>
      </div>
      <p v-else-if="attemptError" class="error-text">{{ attemptError }}</p>
    </article>

    <!-- 领取弹窗 -->
    <div v-if="modal === 'claim'" class="modal-backdrop" data-testid="claim-modal">
      <form class="modal" @submit.prevent="confirmClaim">
        <h3>领取不可归类凭据</h3>
        <p class="muted">凭据 {{ activeRow?.登记编号 }}：{{ activeRow?.失败原因 }}</p>
        <label class="form-field">
          <span>领取人（离线专员）*</span>
          <input v-model="claimOwner" data-testid="claim-owner" required placeholder="如 专员王岚" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="modal = ''">取消</button>
          <button class="btn primary" data-testid="claim-confirm" type="submit">确认领取</button>
        </div>
      </form>
    </div>

    <!-- 离线决定弹窗 -->
    <div v-if="modal === 'decision'" class="modal-backdrop" data-testid="decision-modal">
      <form class="modal" @submit.prevent="confirmDecision">
        <h3>离线复核决定</h3>
        <p class="muted">凭据 {{ activeRow?.登记编号 }}（案例 {{ activeRow?.案例编号 }}）</p>
        <label class="form-field">
          <span>复核人员 *</span>
          <input v-model="decisionForm.owner" data-testid="decision-owner" required />
        </label>
        <label class="form-field">
          <span>最终类别 *（唯一可用于纠错的分类）</span>
          <input v-model="decisionForm.category" data-testid="decision-category" required placeholder="如 账务咨询" />
        </label>
        <label class="form-field">
          <span>复核意见</span>
          <textarea v-model="decisionForm.note" data-testid="decision-note" rows="3" placeholder="离线检验依据"></textarea>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="modal = ''">取消</button>
          <button class="btn primary" data-testid="decision-confirm" type="submit">提交决定</button>
        </div>
      </form>
    </div>

    <!-- 迟到回包弹窗 -->
    <div v-if="modal === 'late'" class="modal-backdrop" data-testid="late-modal">
      <form class="modal" @submit.prevent="confirmLate">
        <h3>登记迟到模型回包</h3>
        <p class="muted">
          原推理尝试 <code>{{ activeRow?.推理尝试号 }}</code> 已留存；迟到回包生成新尝试号，
          若有效分类已存在则只登记不采纳。
        </p>
        <label class="form-field">
          <span>回包形态</span>
          <select v-model="lateForm.mode" data-testid="late-mode">
            <option value="normal">正常候选</option>
            <option value="service_failure">服务失败</option>
            <option value="empty_category">类别为空</option>
            <option value="interrupted">回包中断</option>
          </select>
        </label>
        <label class="form-field">
          <span>候选类别</span>
          <input v-model="lateForm.category" data-testid="late-category" placeholder="正常候选时填写" />
        </label>
        <label class="form-field">
          <span>回包原文（可选）</span>
          <textarea v-model="lateForm.raw" data-testid="late-raw" rows="2"></textarea>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="modal = ''">取消</button>
          <button class="btn primary" data-testid="late-confirm" type="submit">送达回包</button>
        </div>
      </form>
    </div>

    <!-- 回查链路弹窗 -->
    <div v-if="modal === 'trace' && traceData" class="modal-backdrop" data-testid="trace-modal">
      <div class="modal wide">
        <h3>凭据全链路回查 · {{ traceData.voucher.登记编号 }}</h3>

        <dl class="fact-grid">
          <dt>案例编号</dt><dd>{{ traceData.voucher.案例编号 }}</dd>
          <dt>无候选原因</dt><dd>{{ traceData.voucher.失败原因 }}</dd>
          <dt>原推理尝试</dt><dd><code>{{ traceData.voucher.推理尝试号 }}</code></dd>
          <dt>原始回执</dt><dd>{{ traceData.voucher.原始回执编号 }}</dd>
          <dt>领取事实</dt><dd>{{ traceData.voucher.领取人 || '未领取' }} {{ traceData.voucher.领取时间 }}</dd>
          <dt>当前状态</dt><dd>{{ traceData.voucher.status }}</dd>
        </dl>

        <div v-if="traceData.effective_decision" class="decision-box" data-testid="trace-effective">
          <strong>唯一有效分类：{{ traceData.effective_decision.类别 }}</strong>
          <span class="muted">（来源：{{ traceData.effective_decision.来源 }} · {{ traceData.effective_decision.时间 }}）</span>
        </div>

        <h4 class="sub-title">模型回执（含人工领取后的迟到回包）</h4>
        <table class="data-table">
          <thead><tr><th>推理尝试号</th><th>回包状态</th><th>候选</th><th>采纳</th><th>到达时间</th></tr></thead>
          <tbody>
            <tr v-for="receipt in traceData.receipts" :key="String(receipt.id)">
              <td><code>{{ receipt.推理尝试号 }}</code></td>
              <td><span class="badge" :class="badgeClass(receipt.回包状态)">{{ receipt.回包状态 }}</span></td>
              <td>{{ receipt.候选类别 || '（空）' }}</td>
              <td>{{ receipt.是否采纳 }}</td>
              <td>{{ receipt.到达时间 }}</td>
            </tr>
          </tbody>
        </table>

        <div v-if="traceData.voucher.未采纳材料" class="reject-box" data-testid="trace-rejected">
          <h4 class="sub-title">未采纳材料</h4>
          <p>{{ traceData.voucher.未采纳材料 }}</p>
        </div>

        <div v-if="traceData.feedback" class="feedback-box" data-testid="trace-feedback">
          <h4 class="sub-title">纠错工作台凭证</h4>
          <p>
            {{ traceData.feedback.登记编号 }} ｜ 正确类别：{{ traceData.feedback.正确类别 }}
            ｜ 状态：{{ traceData.feedback.status }}
          </p>
        </div>

        <h4 class="sub-title">受理证据时间线</h4>
        <ul class="evidence-list">
          <li v-for="(line, index) in evidenceLines" :key="index">{{ line }}</li>
        </ul>

        <div class="page-actions">
          <button class="btn primary" type="button" @click="modal = ''">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ vouchers.length }} 张不可归类凭据</span>
      <span v-if="actionMessage" class="error-text" data-testid="action-message">{{ actionMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  claimVoucher,
  fetchReceiptByAttempt,
  fetchTrace,
  handback,
  submitDecision,
  submitLateReceipt,
  submitPrediction,
} from '@/api/takeover-service'
import type { ModelReceiptRow, TakeoverVoucher, TraceData } from '@/data/types'

const vouchers = ref<TakeoverVoucher[]>([])
const activeTab = ref('todo')
const actionMessage = ref('')

const predictForm = ref({
  case_id: '',
  text: '',
  mode: null as string | null,
  force_category: '',
  model_version: 'local-text-cls-v1',
})
const predicting = ref(false)
const predictMessage = ref('')
const predictOk = ref(false)

const modal = ref('')
const activeRow = ref<TakeoverVoucher | null>(null)
const claimOwner = ref('')
const decisionForm = ref({ owner: '', category: '', note: '' })
const lateForm = ref({ mode: 'normal', category: '', model_version: '', raw: '' })
const traceData = ref<TraceData | null>(null)

const attemptNo = ref('')
const attemptReceipt = ref<ModelReceiptRow | null>(null)
const attemptError = ref('')

const tabs = computed(() => [
  { label: '待办', value: 'todo', count: countOf('待处理') + countOf('已领取') },
  { label: '待处理', value: '待处理', count: countOf('待处理') },
  { label: '已领取', value: '已领取', count: countOf('已领取') },
  { label: '已接管决定', value: '已接管决定', count: countOf('已接管决定') },
  { label: '已交回纠错', value: '已交回纠错', count: countOf('已交回纠错') },
  { label: '全部', value: 'all', count: vouchers.value.length },
])

const filteredVouchers = computed(() => {
  if (activeTab.value === 'all') return vouchers.value
  if (activeTab.value === 'todo') {
    return vouchers.value.filter((row) => row.status === '待处理' || row.status === '已领取')
  }
  return vouchers.value.filter((row) => row.status === activeTab.value)
})

const evidenceLines = computed(() =>
  (traceData.value?.voucher.受理证据 || '').split(' | ').filter(Boolean),
)

function countOf(status: string): number {
  return vouchers.value.filter((row) => row.status === status).length
}

function badgeClass(state: string): string {
  if (state === '正常候选') return 'badge-ok'
  if (state === '服务失败' || state === '回包中断') return 'badge-bad'
  return 'badge-warn'
}

function prettyRaw(raw: string): string {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2)
  } catch {
    return raw
  }
}

async function reload() {
  const page = await listEntries('takeover_voucher', {})
  vouchers.value = page.items as TakeoverVoucher[]
}

async function submitPredict() {
  predicting.value = true
  predictMessage.value = ''
  try {
    const result = await submitPrediction(predictForm.value)
    predictOk.value = result.ok
    predictMessage.value = result.ok
      ? result.message
      : `${result.message}（凭据未生成）`
    if (result.ok) {
      predictForm.value.case_id = ''
      predictForm.value.text = ''
      predictForm.value.force_category = ''
      await reload()
      activeTab.value = 'todo'
    }
  } catch (error) {
    predictOk.value = false
    predictMessage.value = error instanceof Error ? error.message : '预测请求失败'
  } finally {
    predicting.value = false
  }
}

function openClaim(row: TakeoverVoucher) {
  activeRow.value = row
  claimOwner.value = ''
  modal.value = 'claim'
  actionMessage.value = ''
}

async function confirmClaim() {
  if (!activeRow.value) return
  const result = await claimVoucher(Number(activeRow.value.id), claimOwner.value)
  if (!result.ok) {
    actionMessage.value = result.message
    return
  }
  modal.value = ''
  actionMessage.value = result.message
  await reload()
}

function openDecision(row: TakeoverVoucher) {
  activeRow.value = row
  decisionForm.value = { owner: row.领取人 || '', category: '', note: '' }
  modal.value = 'decision'
  actionMessage.value = ''
}

async function confirmDecision() {
  if (!activeRow.value) return
  const result = await submitDecision(
    Number(activeRow.value.id),
    decisionForm.value.owner,
    decisionForm.value.category,
    decisionForm.value.note,
  )
  if (!result.ok) {
    actionMessage.value = result.message
    return
  }
  modal.value = ''
  actionMessage.value = result.message
  await reload()
}

function openLate(row: TakeoverVoucher) {
  activeRow.value = row
  lateForm.value = { mode: 'normal', category: '', model_version: row.模型版本 || '', raw: '' }
  modal.value = 'late'
  actionMessage.value = ''
}

async function confirmLate() {
  if (!activeRow.value) return
  const result = await submitLateReceipt(Number(activeRow.value.id), lateForm.value)
  if (!result.ok) {
    actionMessage.value = result.message
    return
  }
  modal.value = ''
  actionMessage.value = result.message
  await reload()
}

async function handbackRow(row: TakeoverVoucher) {
  const result = await handback(Number(row.id))
  actionMessage.value = result.message
  if (result.ok) await reload()
}

async function openTrace(row: TakeoverVoucher) {
  activeRow.value = row
  try {
    const result = await fetchTrace(Number(row.id))
    if (!result.ok) {
      actionMessage.value = result.message
      return
    }
    traceData.value = result.data
    modal.value = 'trace'
  } catch (error) {
    actionMessage.value = error instanceof Error ? error.message : '回查失败'
  }
}

async function lookupAttempt() {
  attemptReceipt.value = null
  attemptError.value = ''
  try {
    const result = await fetchReceiptByAttempt(attemptNo.value.trim())
    if (!result.ok) {
      attemptError.value = result.message
      return
    }
    attemptReceipt.value = result.data.receipt
  } catch (error) {
    attemptError.value = error instanceof Error ? error.message : '回查失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.takeover-page { display: flex; flex-direction: column; gap: 16px; }
.panel { background: #fff; border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; }
.panel-head { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
.panel-title { margin: 0 0 10px; font-size: 15px; }
.predict-form { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-end; }
.lookup-form { display: flex; gap: 10px; }
.lookup-form input { flex: 1; border: 1px solid var(--border); border-radius: 6px; padding: 8px; }
.form-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.form-field.grow { flex: 1; min-width: 240px; }
.form-field input, .form-field select, .form-field textarea {
  border: 1px solid var(--border); border-radius: 6px; padding: 8px; font-size: 13px; min-width: 160px;
}
.result-line { margin: 10px 0 0; font-size: 13px; }
.ok-text { color: #047857; }
.tab-row { display: flex; gap: 6px; flex-wrap: wrap; }
.tab { border: 1px solid var(--border); background: #fff; border-radius: 999px; padding: 4px 12px; font-size: 12px; cursor: pointer; }
.tab.active { background: var(--brand); border-color: var(--brand); color: #fff; }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
.badge-ok { background: #dcfce7; color: #166534; }
.badge-warn { background: #fef9c3; color: #854d0e; }
.badge-bad { background: #fee2e2; color: #991b1b; }
.reason-cell { max-width: 240px; }
.muted { color: var(--muted); font-size: 12px; }
.raw-box { background: #0f172a; color: #e2e8f0; padding: 10px; border-radius: 8px; font-size: 12px; overflow: auto; }
.receipt-box { border: 1px solid var(--border); border-radius: 8px; padding: 10px; margin-top: 10px; }
.modal.wide { width: min(860px, 100%); }
.fact-grid { display: grid; grid-template-columns: 110px 1fr 110px 1fr; gap: 6px 12px; font-size: 13px; margin: 8px 0 12px; }
.fact-grid dt { color: var(--muted); }
.fact-grid dd { margin: 0; }
.sub-title { font-size: 13px; margin: 14px 0 6px; }
.decision-box { background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 10px; }
.reject-box { background: #fffbeb; border: 1px solid #fde68a; border-radius: 8px; padding: 8px 10px; }
.feedback-box { background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 8px; padding: 8px 10px; }
.evidence-list { margin: 0; padding-left: 18px; font-size: 12px; color: #334155; display: flex; flex-direction: column; gap: 4px; }
code { background: #f1f5f9; padding: 1px 5px; border-radius: 4px; font-size: 12px; }
</style>
