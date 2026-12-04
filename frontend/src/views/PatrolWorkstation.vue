<template>
  <section class="page patrol-page" data-module="patrol">
    <header class="page-head">
      <div>
        <h2>高湿巡查派工</h2>
        <p class="page-desc">
          按高湿告警时段圈选巡查点并签出派工单；处理搬移回执与交接冲突；核对虫霉防治本轮执行资格。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" type="button" data-testid="patrol-refresh" @click="loadAll">刷新</button>
      </div>
    </header>

    <p v-if="errorMessage" role="alert" class="error-text" data-testid="patrol-error">
      {{ errorMessage }}
    </p>
    <p v-if="noticeMessage" role="status" class="notice-text" data-testid="patrol-notice">
      {{ noticeMessage }}
    </p>

    <!-- 1. 告警区域对照图 -->
    <section class="panel" data-testid="zone-section">
      <h3>1. 告警区域对照图 · 按告警时段圈选巡查点</h3>
      <div class="alert-tabs">
        <button
          v-for="alert in alerts"
          :key="alert.id"
          type="button"
          :class="['alert-chip', { active: alert.id === selectedAlertId }]"
          :data-testid="`alert-${alert.id}`"
          @click="selectAlert(alert.id)"
        >
          {{ alert.展厅 }}高湿 · {{ alert.开始时间 }}~{{ alert.结束时间 }}
        </button>
        <span v-if="!alerts.length" class="muted">暂无生效中的高湿告警</span>
      </div>

      <div v-if="zone" class="zone-body">
        <div class="zone-head">
          <span class="tag">{{ zone.alert.展厅 }} · {{ zone.alert.监测点 }}</span>
          <span class="muted">轮次 {{ zone.alert.轮次 }} · 本班上限 {{ zone.alert.本轮上限 ?? '不限' }} 趟</span>
        </div>

        <div class="zone-map" data-testid="zone-map">
          <div
            v-for="point in zone.points"
            :key="point.监测点编号"
            :class="['map-point', { picked: pickedPoints.includes(point.监测点编号) }]"
            :style="mapStyle(point)"
            :data-testid="`point-${point.监测点编号}`"
            @click="togglePoint(point.监测点编号)"
            :title="`${point.区域说明}｜暴露藏品 ${point.暴露藏品数} 件`"
          >
            <strong>{{ point.监测点编号 }}</strong>
            <span>{{ point.展柜 }}</span>
            <span class="point-count">暴露 {{ point.暴露藏品数 }}</span>
          </div>
          <p v-if="!zone.points.length" class="empty-state">该展厅没有可选巡查点</p>
        </div>

        <div class="zone-legend">
          <span><i class="dot picked-dot"></i>已圈选</span>
          <span><i class="dot point-dot"></i>可选巡查点</span>
          <span><i class="dot excluded-dot"></i>不可凭位置纳入</span>
        </div>

        <div class="zone-columns">
          <div>
            <h4>巡查点暴露清单</h4>
            <table class="data-table compact">
              <thead><tr><th>监测点</th><th>展柜</th><th>暴露藏品</th></tr></thead>
              <tbody>
                <tr v-for="point in zone.points" :key="point.监测点编号" :class="{ picked: pickedPoints.includes(point.监测点编号) }">
                  <td>{{ point.监测点编号 }}</td>
                  <td>{{ point.展柜 }}</td>
                  <td>
                    <span v-if="!point.暴露藏品.length" class="muted">无（仅点位巡查）</span>
                    <span v-for="art in point.暴露藏品" :key="art.藏品编号" class="tag">
                      {{ art.藏品编号 }} {{ art.藏品名称 }}
                    </span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <div>
            <h4>不纳入巡查组</h4>
            <ul class="exclude-list" data-testid="excluded-artifacts">
              <li v-for="art in zone.excluded_artifacts" :key="art.藏品编号">
                <strong>{{ art.藏品编号 }}</strong> {{ art.藏品名称 }}
                <small>当前在{{ art.当前展厅 }}{{ art.当前展柜 }}：{{ art.排除原因 }}</small>
              </li>
              <li v-for="point in zone.excluded_points" :key="point.监测点编号">
                <strong>{{ point.监测点编号 }}</strong>（{{ point.展厅 }}）
                <small>{{ point.不可选原因 }}</small>
              </li>
              <li v-if="!zone.excluded_artifacts.length && !zone.excluded_points.length" class="muted">无</li>
            </ul>
          </div>
        </div>

        <form class="issue-form" data-testid="issue-form" @submit.prevent="submitIssue">
          <label>
            <span>执行人</span>
            <select v-model="issueForm.执行人" data-testid="issue-person">
              <option v-for="person in candidatePersons" :key="person" :value="person">{{ person }}</option>
            </select>
          </label>
          <label>
            <span>签发人</span>
            <input v-model="issueForm.签发人" data-testid="issue-issuer" />
          </label>
          <label class="grow">
            <span>已圈选巡查点</span>
            <input :value="pickedPoints.join('、') || '请点击左侧巡查点圈选'" readonly data-testid="picked-points" />
          </label>
          <button class="btn primary" type="submit" data-testid="issue-dispatch" :disabled="issuing">
            {{ issuing ? '签出中…' : '签出巡查派工单' }}
          </button>
        </form>
      </div>
    </section>

    <!-- 2. 已签出派工单 -->
    <section class="panel" data-testid="dispatches-section">
      <h3>2. 已签出巡查派工单 · 签发监测点与起止时间可回查</h3>
      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr>
            <th>单号</th><th>展厅</th><th>签发监测点</th><th>签发起止</th>
            <th>执行人 / 持有人</th><th>交接状态</th><th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="d in dispatches" :key="d.id" :data-testid="`dispatch-${d.id}`">
            <td>{{ d.单号 }}</td>
            <td>{{ d.展厅 }}</td>
            <td>{{ d.签发监测点 }}</td>
            <td>{{ d.签发开始时间 }}~{{ d.签发结束时间 }}</td>
            <td>{{ d.执行人 }} / {{ d.当前持有人 }}</td>
            <td>{{ d.交接状态 }}</td>
            <td class="row-actions">
              <button class="link" type="button" :data-testid="`detail-${d.id}`" @click="openDetail(d.id)">查看回查</button>
            </td>
          </tr>
          <tr v-if="!dispatches.length"><td colspan="7" class="empty-state">本班尚无派工单</td></tr>
        </tbody>
      </table></div>

      <div v-if="detail" class="detail-card" data-testid="dispatch-detail">
        <h4>{{ detail.单号 }} · 签发回查</h4>
        <dl class="detail-grid">
          <div><dt>签发监测点</dt><dd>{{ detail.issued_snapshot.签发监测点 }}</dd></div>
          <div><dt>签发起止</dt><dd>{{ detail.issued_snapshot.签发开始时间 }}~{{ detail.issued_snapshot.签发结束时间 }}</dd></div>
          <div><dt>签发人 / 执行人</dt><dd>{{ detail.签发人 }} / {{ detail.issued_snapshot.执行人 }}</dd></div>
          <div><dt>签出时间</dt><dd>{{ detail.issued_snapshot.签出时间 }}</dd></div>
        </dl>
        <table class="data-table compact">
          <thead><tr><th>项</th><th>展厅</th><th>展柜</th><th>监测点</th><th>对象</th><th>要求</th><th>执行状态</th><th>执行人</th></tr></thead>
          <tbody>
            <tr v-for="item in detail.items" :key="item.id">
              <td>{{ item.id }}</td>
              <td>{{ item.展厅 }}</td>
              <td>{{ item.展柜 }}</td>
              <td>{{ item.监测点 }}</td>
              <td>{{ item.藏品编号 || '—' }} {{ item.藏品名称 }}</td>
              <td>{{ item.核验要求 }}</td>
              <td>{{ item.执行状态 }}</td>
              <td>{{ item.执行人 || '待指派' }}<span v-if="item.跟进人?.length" class="muted">（跟进 {{ item.跟进人.join('、') }}）</span></td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 3. 现场可执行性与交接 -->
    <section class="panel" data-testid="handover-section">
      <h3>3. 携带原单到现场 · 可执行性核对与交接</h3>
      <div class="inline-form">
        <label>
          <span>派工单</span>
          <select v-model.number="handoverDispatchId" data-testid="handover-dispatch">
            <option v-for="d in dispatches" :key="d.id" :value="d.id">{{ d.单号 }}（{{ d.展厅 }}）</option>
          </select>
        </label>
        <label>
          <span>核对人员</span>
          <select v-model="checkPerson" data-testid="check-person">
            <option v-for="person in candidatePersons" :key="person" :value="person">{{ person }}</option>
          </select>
        </label>
        <button class="btn" type="button" data-testid="run-check" @click="runCheck">核对能否执行</button>
        <button class="btn" type="button" data-testid="supplement-receipt" @click="doSupplement">补传搬移回执</button>
        <button class="btn" type="button" data-testid="request-resume" @click="doResume">请求按原单继续（甲）</button>
        <button class="btn" type="button" data-testid="request-takeover" @click="doTakeover">申请接手 B 厅（乙）</button>
      </div>

      <div v-if="check" class="check-card" :data-testid="`check-result-${check.person}`">
        <h4>{{ check.person }} 在 {{ check.current_hall }} · {{ check.can_execute ? '可执行' : '不可整单执行' }}</h4>
        <p class="muted">{{ check.summary }}（交接状态：{{ check.handover_state }}）</p>
        <div class="check-columns">
          <div>
            <h5>可执行柜位</h5>
            <span v-for="item in check.executable_items" :key="item.id" class="tag good">
              {{ item.展厅 }}{{ item.展柜 }} {{ item.藏品编号 || '点位' }}
            </span>
            <span v-if="!check.executable_items.length" class="muted">无</span>
          </div>
          <div>
            <h5>需交接对象</h5>
            <ul class="exclude-list">
              <li v-for="item in check.items_to_handover" :key="item.id">
                {{ item.展厅 }}{{ item.展柜 }} {{ item.藏品编号 }} → {{ item.交接展厅 }}（{{ item.交接状态 }}）
                <small>{{ item.交接原因 }}</small>
              </li>
              <li v-if="!check.items_to_handover.length" class="muted">无</li>
            </ul>
          </div>
          <div>
            <h5>被阻塞柜位</h5>
            <ul class="exclude-list">
              <li v-for="item in check.blocked_items" :key="item.id">
                {{ item.展厅 }}{{ item.展柜 }} {{ item.藏品编号 }}
                <small>{{ item.阻塞原因 }}</small>
              </li>
              <li v-if="!check.blocked_items.length" class="muted">无</li>
            </ul>
          </div>
        </div>
      </div>

      <div v-if="conflicts.length" class="conflict-card" data-testid="conflicts">
        <h4>交接冲突（{{ conflicts.length }}）</h4>
        <div v-for="conflict in conflicts" :key="conflict.dispatch_id" class="conflict-row">
          <div>
            <strong>{{ conflict.单号 }}</strong> · {{ conflict.展厅 }}
            <ul>
              <li v-for="request in conflict.requests" :key="request.id">
                {{ request.申请人 }}：{{ request.类型 }} · {{ request.状态 }}
              </li>
            </ul>
          </div>
          <button
            class="btn primary"
            type="button"
            :disabled="!conflict.可裁决"
            :data-testid="`resolve-${conflict.dispatch_id}`"
            @click="doResolve(conflict.dispatch_id)"
          >
            按厅分工裁决
          </button>
        </div>
        <p v-if="conflicts.some((c) => !c.可裁决)" class="muted">
          需甲、乙两人的申请都在待裁决状态才能裁决。
        </p>
      </div>
    </section>

    <!-- 4. 复查结果 -->
    <section class="panel" data-testid="results-section">
      <h3>4. 现场复查结果 · 同柜同段告警只形成一份待提交结果</h3>
      <form class="inline-form" data-testid="result-form" @submit.prevent="submitResult">
        <label>
          <span>派工单</span>
          <select v-model.number="resultForm.派工单" data-testid="result-dispatch">
            <option v-for="d in dispatches" :key="d.id" :value="d.id">{{ d.单号 }}</option>
          </select>
        </label>
        <label>
          <span>监测点</span>
          <select v-model="resultForm.监测点" data-testid="result-point">
            <option value="MP-B01">MP-B01（B厅B-01）</option>
            <option value="MP-A01">MP-A01（A厅A-01）</option>
            <option value="MP-A02">MP-A02（A厅A-02）</option>
            <option value="MP-A03">MP-A03（A厅A-03）</option>
          </select>
        </label>
        <label>
          <span>结果人</span>
          <select v-model="resultForm.结果人" data-testid="result-person">
            <option v-for="person in candidatePersons" :key="person" :value="person">{{ person }}</option>
          </select>
        </label>
        <label class="grow">
          <span>复查结论</span>
          <input v-model="resultForm.结论" data-testid="result-conclusion" />
        </label>
        <button class="btn primary" type="submit" data-testid="submit-result">登记复查结果</button>
      </form>

      <div v-if="workbench" class="workbench-results">
        <p data-testid="b-hall-results">
          B 厅有效复查结果：<strong>{{ workbench.b_hall_results.count }}</strong> 张
          <span v-if="workbench.b_hall_results.valid.length" class="tag">{{ workbench.b_hall_results.valid.join('、') }}</span>
          <span :class="['tag', workbench.b_hall_results.唯一结果 ? 'good' : 'bad']">
            {{ workbench.b_hall_results.唯一结果 ? '唯一性满足' : '出现重复结果' }}
          </span>
        </p>
        <table class="data-table compact">
          <thead><tr><th>结果编号</th><th>展厅</th><th>展柜</th><th>监测点</th><th>跟进人</th><th>状态</th></tr></thead>
          <tbody>
            <tr v-for="result in workbench.results" :key="result.id" :data-testid="`result-${result.id}`">
              <td>{{ result.结果编号 }}</td>
              <td>{{ result.展厅 }}</td>
              <td>{{ result.展柜 }}</td>
              <td>{{ result.监测点 }}</td>
              <td>{{ (result.跟进人 ?? []).join('、') }}</td>
              <td>{{ result.status }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- 5. 虫霉防治 -->
    <section class="panel" data-testid="pest-section">
      <h3>5. 虫霉防治工作台 · 本轮唯一执行资格</h3>
      <div v-if="workbench" class="pest-body">
        <div class="stat-row">
          <article class="stat-card">
            <span class="stat-label">可领取人数</span>
            <strong class="stat-value">{{ workbench.summary.可领取人数 }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">已领取</span>
            <strong class="stat-value">{{ workbench.summary.已领取 ?? '—' }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">待核对实际暴露</span>
            <strong class="stat-value">{{ workbench.summary.待核对实际暴露 }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">不进入巡查组</span>
            <strong class="stat-value">{{ workbench.summary.不进入巡查组 }}</strong>
          </article>
        </div>

        <table class="data-table compact" data-testid="claimers">
          <thead><tr><th>人员</th><th>当前展厅</th><th>负责展厅</th><th>可领取</th><th>原因</th><th>操作</th></tr></thead>
          <tbody>
            <tr v-for="claimer in workbench.claimers" :key="claimer.人员">
              <td>{{ claimer.人员 }}</td>
              <td>{{ claimer.当前展厅 }}</td>
              <td>{{ (claimer.负责展厅 ?? []).join('、') }}</td>
              <td>{{ claimer.可领取 ? '可领取' : '不可' }}</td>
              <td>{{ claimer.原因 }}</td>
              <td>
                <button
                  class="link"
                  type="button"
                  :disabled="!claimer.可领取"
                  :data-testid="`claim-${claimer.人员}`"
                  @click="doClaim(claimer.人员)"
                >领取本轮资格</button>
              </td>
            </tr>
          </tbody>
        </table>

        <h4>需核对实际暴露的藏品</h4>
        <ul class="exclude-list" data-testid="exposure-checks">
          <li v-for="checkItem in workbench.exposure_checks" :key="checkItem.派工单项">
            <strong>{{ checkItem.藏品编号 }}</strong> {{ checkItem.藏品名称 }} · {{ checkItem.要求 }}
            <small>{{ checkItem.核对提示 }}</small>
            <small>实际暴露：
              <span v-for="(exposure, index) in checkItem.实际暴露记录" :key="index">
                {{ exposure.展厅 }}{{ exposure.展柜 }} {{ exposure.进入时间 }}~{{ exposure.离开时间 || '持续' }}；
              </span>
            </small>
          </li>
          <li v-if="!workbench.exposure_checks.length" class="muted">无</li>
        </ul>

        <p v-if="workbench.claim" class="claim-banner" data-testid="active-claim">
          本轮 {{ workbench.轮次 }} 唯一执行资格已由 <strong>{{ workbench.claim.人员 }}</strong> 领取；
          其他人不能再领取。
        </p>
      </div>
    </section>

    <!-- 6. 审计 -->
    <section class="panel" data-testid="audit-section">
      <h3>6. 签发与交接审计</h3>
      <ul class="audit-list">
        <li v-for="entry in audit" :key="entry.id">
          <strong>{{ entry.动作 }}</strong> · {{ entry.操作人 }} · {{ entry.时间 }}
          <small>{{ entry.详情 }}</small>
          <small class="muted">监测点 {{ entry.监测点 }}｜{{ entry.开始时间 }}~{{ entry.结束时间 }}</small>
        </li>
        <li v-if="!audit.length" class="muted">暂无审计记录</li>
      </ul>
    </section>
  </section>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'

import {
  claimRound,
  createResult,
  fetchAlerts,
  fetchAudit,
  fetchConflicts,
  fetchDispatches,
  fetchDispatch,
  fetchExecutionCheck,
  fetchPestWorkbench,
  fetchZoneMap,
  issueDispatch,
  requestResume,
  requestTakeover,
  resolveConflict,
  supplementReceipt,
} from '@/api/patrol-service'

type AlertRow = Record<string, any>

const alerts = ref<AlertRow[]>([])
const selectedAlertId = ref<number | null>(null)
const zone = ref<Record<string, any> | null>(null)
const pickedPoints = ref<string[]>([])
const dispatches = ref<Record<string, any>[]>([])
const detail = ref<Record<string, any> | null>(null)
const check = ref<Record<string, any> | null>(null)
const conflicts = ref<Record<string, any>[]>([])
const workbench = ref<Record<string, any> | null>(null)
const audit = ref<Record<string, any>[]>([])

const errorMessage = ref('')
const noticeMessage = ref('')
const issuing = ref(false)
const selectedRound = ref('R-20261204-1')

const candidatePersons = ['甲', '乙']
const issueForm = reactive({ 执行人: '甲', 签发人: '领班' })
const handoverDispatchId = ref(1)
const checkPerson = ref('甲')
const resultForm = reactive({ 派工单: 1, 监测点: 'MP-B01', 结果人: '乙', 结论: 'B厅画布无新增霉斑，实际暴露已核验' })

function mapStyle(point: Record<string, any>) {
  return {
    left: `${Number(point.坐标X ?? 0)}px`,
    top: `${Number(point.坐标Y ?? 0)}px`,
    width: `${Number(point.宽 ?? 90)}px`,
    height: `${Number(point.高 ?? 90)}px`,
  }
}

function fail(error: unknown) {
  errorMessage.value = error instanceof Error ? error.message : '操作失败'
  noticeMessage.value = ''
}

function notify(message: string) {
  noticeMessage.value = message
  errorMessage.value = ''
}

async function selectAlert(alertId: number) {
  selectedAlertId.value = alertId
  pickedPoints.value = []
  try {
    zone.value = await fetchZoneMap(alertId)
    selectedRound.value = String(zone.value?.alert?.轮次 ?? selectedRound.value)
    // 默认选中告警主监测点，便于领班直接确认。
    const primary = String(zone.value?.alert?.监测点 ?? '')
    if (zone.value?.points?.some((point: Record<string, any>) => point.监测点编号 === primary)) {
      pickedPoints.value = [primary]
    }
  } catch (error) {
    zone.value = null
    fail(error)
  }
}

function togglePoint(code: string) {
  if (!zone.value?.points?.some((point: Record<string, any>) => point.监测点编号 === code)) return
  pickedPoints.value = pickedPoints.value.includes(code)
    ? pickedPoints.value.filter((item) => item !== code)
    : [...pickedPoints.value, code]
}

async function submitIssue() {
  if (!selectedAlertId.value) return
  if (!pickedPoints.value.length) {
    fail(new Error('请先在告警时段内圈选巡查点'))
    return
  }
  issuing.value = true
  try {
    const result = await issueDispatch({
      告警: selectedAlertId.value,
      执行人: issueForm.执行人,
      签发人: issueForm.签发人,
      监测点: pickedPoints.value,
    })
    notify(`已签出 ${result.单号}，签发监测点 ${result.签发监测点}，起止 ${result.签发开始时间}~${result.签发结束时间}`)
    await loadAll()
  } catch (error) {
    fail(error)
  } finally {
    issuing.value = false
  }
}

async function openDetail(id: number) {
  try {
    detail.value = await fetchDispatch(id)
  } catch (error) {
    fail(error)
  }
}

async function runCheck() {
  try {
    check.value = await fetchExecutionCheck(handoverDispatchId.value, checkPerson.value)
    await refreshAfterChange(false)
  } catch (error) {
    fail(error)
  }
}

async function doSupplement() {
  try {
    const result = await supplementReceipt(1, '领班')
    notify(result.message)
    await refreshAfterChange(false)
  } catch (error) {
    fail(error)
  }
}

async function doResume() {
  try {
    await requestResume(handoverDispatchId.value, '甲')
    notify('甲已提交按原单继续申请')
    await refreshAfterChange(false)
  } catch (error) {
    fail(error)
  }
}

async function doTakeover() {
  try {
    await requestTakeover(handoverDispatchId.value, '乙')
    notify('乙已提交在B厅接手的申请')
    await refreshAfterChange(false)
  } catch (error) {
    fail(error)
  }
}

async function doResolve(id: number) {
  try {
    await resolveConflict(id)
    notify('交接冲突已按厅分工裁决：甲继续A厅原单，乙接手B厅实地核验')
    await refreshAfterChange(true)
  } catch (error) {
    fail(error)
  }
}

async function submitResult() {
  try {
    const result = await createResult({
      派工单: resultForm.派工单,
      监测点: resultForm.监测点,
      结果人: resultForm.结果人,
      结论: resultForm.结论,
      藏品核验: [{ 藏品编号: 'ARTI-0003', 核验结果: '无新增霉斑' }],
    })
    notify(result.message)
    await refreshAfterChange(false)
  } catch (error) {
    fail(error)
  }
}

async function doClaim(person: string) {
  try {
    await claimRound(person, selectedRound.value)
    notify(`本轮巡查执行资格已由${person}领取`)
    await refreshAfterChange(false)
  } catch (error) {
    fail(error)
  }
}

async function refreshAfterChange(recheck: boolean) {
  try {
    const [dispatchPayload, conflictPayload, workbenchPayload, auditPayload] = await Promise.all([
      fetchDispatches(selectedRound.value),
      fetchConflicts(),
      fetchPestWorkbench(selectedRound.value),
      fetchAudit(),
    ])
    dispatches.value = dispatchPayload.items
    conflicts.value = conflictPayload.conflicts
    workbench.value = workbenchPayload
    audit.value = auditPayload.items
    if (detail.value) detail.value = await fetchDispatch(detail.value.id)
    if (recheck && check.value) {
      check.value = await fetchExecutionCheck(handoverDispatchId.value, checkPerson.value)
    }
  } catch (error) {
    fail(error)
  }
}

async function loadAll() {
  errorMessage.value = ''
  try {
    const payload = await fetchAlerts()
    alerts.value = payload.items
    const current = alerts.value.find((alert) => alert.id === selectedAlertId.value) ?? alerts.value[0]
    if (current) {
      if (!zone.value || zone.value.alert.id !== current.id) {
        await selectAlert(Number(current.id))
      } else {
        zone.value = await fetchZoneMap(Number(current.id))
      }
    }
    await refreshAfterChange(true)
  } catch (error) {
    fail(error)
  }
}

onMounted(loadAll)
</script>

<style scoped>
.panel {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 18px;
  margin-bottom: 18px;
}
.panel h3 { margin: 0 0 12px; font-size: 17px; }
.panel h4 { margin: 14px 0 8px; font-size: 14px; }
.panel h5 { margin: 0 0 6px; font-size: 13px; color: var(--muted); }
.alert-tabs { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 12px; }
.alert-chip {
  border: 1px solid var(--border);
  background: #f4f7f2;
  border-radius: 16px;
  padding: 6px 12px;
  cursor: pointer;
  font-size: 13px;
}
.alert-chip.active { background: #dce9cc; border-color: #708c70; font-weight: 700; }
.zone-head { display: flex; gap: 12px; align-items: center; margin-bottom: 8px; }
.zone-map {
  position: relative;
  height: 380px;
  border: 1px solid var(--border);
  border-radius: 10px;
  background: linear-gradient(#f8faf6, #eef3ea);
  overflow: hidden;
}
.map-point {
  position: absolute;
  border: 2px dashed #9eafa4;
  border-radius: 8px;
  background: rgb(255 255 255 / 70%);
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  gap: 2px;
  cursor: pointer;
  font-size: 12px;
  padding: 4px;
  transition: all 0.15s;
}
.map-point.picked { border-style: solid; border-color: #ab6e29; background: #fbefdd; box-shadow: 0 0 0 3px rgb(171 110 41 / 18%); }
.point-count { color: var(--muted); font-size: 11px; }
.zone-legend { display: flex; gap: 16px; font-size: 12px; margin: 8px 0; color: var(--muted); }
.dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 4px; }
.picked-dot { background: #ab6e29; }
.point-dot { background: #9eafa4; }
.excluded-dot { background: #c7d0ca; }
.zone-columns, .check-columns {
  display: grid;
  grid-template-columns: 1.3fr 1fr;
  gap: 16px;
}
.check-columns { grid-template-columns: repeat(3, 1fr); }
@media (max-width: 900px) {
  .zone-columns, .check-columns { grid-template-columns: 1fr; }
}
.issue-form, .inline-form {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-end;
  margin-top: 14px;
  padding-top: 14px;
  border-top: 1px dashed var(--border);
}
.issue-form label, .inline-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.issue-form select, .issue-form input, .inline-form select, .inline-form input {
  font: inherit;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 7px 9px;
  color: #192e27;
}
.grow { flex: 1 1 220px; }
.grow input { width: 100%; }
.exclude-list { margin: 0; padding-left: 18px; font-size: 13px; }
.exclude-list li { margin-bottom: 6px; }
.exclude-list small { display: block; color: var(--muted); font-size: 12px; }
.tag { display: inline-block; font-size: 11px; padding: 2px 8px; border-radius: 10px; background: #e6ede7; margin: 2px 4px 2px 0; }
.tag.good { background: #dcfce7; color: #166534; }
.tag.bad { background: #fee2e2; color: #b42318; }
.detail-card, .check-card, .conflict-card {
  margin-top: 14px;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  background: #fafcf9;
}
.detail-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; margin: 0 0 12px; }
.detail-grid dt { font-size: 12px; color: var(--muted); }
.detail-grid dd { margin: 2px 0 0; font-size: 13px; }
.conflict-row { display: flex; justify-content: space-between; gap: 12px; align-items: center; border-top: 1px dashed var(--border); padding: 8px 0; }
.claim-banner { background: #dcfce7; border: 1px solid #86efac; color: #166534; padding: 10px 12px; border-radius: 8px; font-size: 13px; }
.audit-list { margin: 0; padding-left: 18px; font-size: 13px; }
.audit-list li { margin-bottom: 8px; }
.audit-list small { display: block; color: var(--muted); font-size: 12px; }
.notice-text { color: #166534; background: #f0fdf4; border: 1px solid #bbf7d0; padding: 8px 12px; border-radius: 8px; }
.muted { color: var(--muted); }
.patrol-page .data-table.compact th, .patrol-page .data-table.compact td { padding: 6px 8px; font-size: 12px; }
</style>
