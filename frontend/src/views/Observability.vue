<template>
  <div class="app-layout">
    <SidebarNav />

    <main class="main-content">
      <header class="content-header">
        <div>
          <h1>系统可观测数据</h1>
          <p class="header-meta">
            <span :class="['polling-dot', { active: store.pollingEnabled }]"></span>
            {{ store.pollingEnabled ? '自动刷新中' : '自动刷新已暂停' }}
            <span v-if="store.latestUpdatedAt"> · 最近更新 {{ formatTime(store.latestUpdatedAt) }}</span>
          </p>
        </div>
        <button class="refresh-btn" :disabled="store.isAnyLoading" @click="manualRefresh">
          {{ store.isAnyLoading ? '刷新中...' : '立即刷新' }}
        </button>
      </header>

      <div class="content-body">
        <div v-if="store.errors.stats" class="error-banner" role="alert">
          <span>{{ store.errors.stats }}</span>
          <button @click="store.refreshStats()">重试</button>
        </div>

        <!-- Metric cards -->
        <div class="metrics-grid" aria-label="系统概览指标">
          <div class="metric-card">
            <span>总文献量</span>
            <strong>{{ store.loading.stats && !store.stats ? '…' : store.paperCount }}</strong>
          </div>
          <div class="metric-card">
            <span>总 Chunk 数</span>
            <strong>{{ store.loading.stats && !store.stats ? '…' : store.chunkCount }}</strong>
          </div>
          <div class="metric-card">
            <span>总问答数</span>
            <strong>{{ store.loading.stats && !store.stats ? '…' : store.totalQueries }}</strong>
          </div>
          <div class="metric-card">
            <span>平均延迟</span>
            <strong>{{ Math.round(store.averageLatency) }}ms</strong>
          </div>
          <div class="metric-card">
            <span>导入成功率</span>
            <strong :class="{ 'metric-danger': store.successRate < 80 }">{{ store.successRate }}%</strong>
          </div>
        </div>

        <!-- Ingestion pipeline section -->
        <section class="observability-section" aria-labelledby="ingestion-heading">
          <div class="section-header">
            <div>
              <h3 id="ingestion-heading">文档解析与入库流水线</h3>
              <p>
                {{ store.pipelineSummary.active }} 个进行中 ·
                {{ store.pipelineSummary.failed }} 个失败 ·
                平均进度 {{ store.pipelineSummary.averageProgress }}%
              </p>
            </div>
            <div class="section-actions">
              <!-- Status filter -->
              <div class="filter-tabs" role="group" aria-label="按状态筛选任务">
                <button
                  v-for="tab in filterTabs"
                  :key="tab.key"
                  :class="['filter-tab', { active: statusFilter === tab.key }]"
                  @click="statusFilter = tab.key"
                >
                  {{ tab.label }}
                  <span v-if="tab.count > 0" class="tab-count">{{ tab.count }}</span>
                </button>
              </div>
              <button class="ghost-btn" :disabled="store.loading.ingestion" @click="store.refreshIngestion()">
                {{ store.loading.ingestion ? '刷新中...' : '刷新' }}
              </button>
            </div>
          </div>

          <div v-if="store.errors.ingestion" class="section-error" role="alert">
            <span>{{ store.errors.ingestion }}</span>
            <button @click="store.refreshIngestion()">重试</button>
          </div>

          <div v-if="store.loading.ingestion && !store.ingestionTasks.length" class="empty-list">
            正在加载入库任务...
          </div>
          <div v-else-if="filteredTasks.length" class="tasks-container" aria-live="polite">
            <article
              v-for="task in filteredTasks"
              :key="task.id"
              :class="['task-progress-card', normalizedStage(task), { 'task-active': isActiveTask(task) }]"
            >
              <div class="task-meta">
                <span class="task-name">{{ task.title || task.file_name || `任务 ${task.id}` }}</span>
                <div class="task-meta-right">
                  <span v-if="isActiveTask(task) && elapsedLabel(task.started_at || task.created_at)" class="elapsed-label">
                    {{ elapsedLabel(task.started_at || task.created_at) }}
                  </span>
                  <span :class="['stage-tag', normalizedStage(task)]">{{ stageLabel(task.stage || task.status) }}</span>
                </div>
              </div>
              <div
                class="progress-bar-wrapper"
                role="progressbar"
                :aria-label="`${task.title || task.file_name || `任务 ${task.id}`} 入库进度`"
                aria-valuemin="0"
                aria-valuemax="100"
                :aria-valuenow="progressValue(task.progress)"
                :aria-valuetext="`${stageLabel(task.stage || task.status)}，${progressValue(task.progress)}%`"
              >
                <div :class="['progress-bar-fill', { 'bar-active': isActiveTask(task) }]" :style="{ width: `${progressValue(task.progress)}%` }"></div>
              </div>
              <div class="task-foot">
                <span>{{ progressValue(task.progress) }}%</span>
                <span v-if="task.error_msg || task.error" class="task-error" :title="task.error_msg || task.error || undefined">
                  {{ task.error_msg || task.error }}
                </span>
                <span>{{ formatTime(task.updated_at || task.started_at || task.created_at) }}</span>
                <button
                  v-if="isFailed(task)"
                  class="retry-btn"
                  :disabled="store.retryingTaskId === task.id"
                  @click="store.retryTask(task.id)"
                >
                  {{ store.retryingTaskId === task.id ? '重试中...' : '重试任务' }}
                </button>
              </div>
            </article>
          </div>
          <div v-else-if="!store.loading.ingestion" class="empty-list">
            {{ statusFilter === 'all' ? '目前没有入库任务。' : `没有${filterTabs.find(t => t.key === statusFilter)?.label}的任务。` }}
          </div>
        </section>

        <!-- Query logs section -->
        <section class="observability-section" aria-labelledby="logs-heading">
          <div class="section-header">
            <div>
              <h3 id="logs-heading">问答检索日志</h3>
              <p v-if="store.lastUpdated.queryLogs">最近更新 {{ formatTime(store.lastUpdated.queryLogs) }}</p>
            </div>
            <button class="ghost-btn" :disabled="store.loading.queryLogs" @click="store.refreshQueryLogs()">
              {{ store.loading.queryLogs ? '刷新中...' : '刷新日志' }}
            </button>
          </div>
          <div v-if="store.errors.queryLogs" class="section-error" role="alert">
            <span>{{ store.errors.queryLogs }}</span>
            <button @click="store.refreshQueryLogs()">重试</button>
          </div>
          <div class="table-container">
            <table>
              <caption>最近的问答检索日志</caption>
              <thead>
                <tr>
                  <th scope="col">提问</th>
                  <th scope="col">响应时间</th>
                  <th scope="col">Prompt Token</th>
                  <th scope="col">Completion Token</th>
                  <th scope="col">时间</th>
                </tr>
              </thead>
              <tbody>
                <tr v-if="store.loading.queryLogs && !store.queryLogs.length">
                  <td colspan="5" class="empty-row">正在加载查询日志...</td>
                </tr>
                <tr v-for="log in store.queryLogs" :key="log.id">
                  <td class="question-text" :title="log.question">{{ log.question }}</td>
                  <td><span :class="['latency-badge', latencyLevel(log.latency_ms)]">{{ log.latency_ms }} ms</span></td>
                  <td>{{ log.prompt_tokens }}</td>
                  <td>{{ log.completion_tokens }}</td>
                  <td>{{ formatTime(log.created_at) }}</td>
                </tr>
                <tr v-if="!store.loading.queryLogs && !store.queryLogs.length">
                  <td colspan="5" class="empty-row">暂无查询日志</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue';
import type { IngestionTask } from '../api';
import { useAuthStore } from '../stores/auth';
import { useObservabilityStore } from '../stores/observability';
import SidebarNav from '../components/SidebarNav.vue';

useAuthStore();
const store = useObservabilityStore();

type FilterKey = 'all' | 'active' | 'failed';
const statusFilter = ref<FilterKey>('all');
const now = ref(Date.now());
let nowTimer: number | undefined;

const ACTIVE_STAGES = new Set(['pending', 'queued', 'parsing', 'indexing', 'running', 'processing']);

const stageMap: Record<string, string> = {
  queued: '排队中', parsing: '解析中', indexing: '索引中', done: '完成',
  completed: '完成', failed: '失败', pending: '等待中', running: '运行中', processing: '处理中',
};
const failedStages = new Set(['failed', 'error']);

function stageLabel(stage?: string) { return stageMap[stage || ''] || stage || '未知'; }
function normalizedStage(task: IngestionTask) { return String(task.stage || task.status || '').toLowerCase(); }
function isFailed(task: IngestionTask) { return failedStages.has(normalizedStage(task)) || failedStages.has(String(task.status || '').toLowerCase()); }
function isActiveTask(task: IngestionTask) { return ACTIVE_STAGES.has(normalizedStage(task)); }
function progressValue(value?: number) { return Math.max(0, Math.min(100, Math.round(Number(value || 0)))); }

function elapsedLabel(dateStr?: string | null): string {
  if (!dateStr) return '';
  const ms = now.value - parseBackendTime(dateStr).getTime();
  if (ms < 0) return '';
  const secs = Math.floor(ms / 1000);
  if (secs < 60) return `${secs}s`;
  const mins = Math.floor(secs / 60);
  return `${mins}m ${secs % 60}s`;
}

function latencyLevel(ms: number): string {
  if (ms < 1000) return 'fast';
  if (ms < 5000) return 'medium';
  return 'slow';
}

const filterTabs = computed(() => [
  { key: 'all' as FilterKey, label: '全部', count: store.ingestionTasks.length },
  { key: 'active' as FilterKey, label: '进行中', count: store.activeTasks.length },
  { key: 'failed' as FilterKey, label: '失败', count: store.failedTasks.length },
]);

const filteredTasks = computed(() => {
  switch (statusFilter.value) {
    case 'active': return store.ingestionTasks.filter(isActiveTask);
    case 'failed': return store.ingestionTasks.filter(isFailed);
    default: return store.ingestionTasks;
  }
});

function parseBackendTime(value: string) {
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/.test(value)) return new Date(`${value}Z`);
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(value)) return new Date(`${value.replace(' ', 'T')}Z`);
  return new Date(value);
}
function formatTime(value?: string | null) {
  if (!value) return '-';
  const date = parseBackendTime(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  }).format(date);
}
async function manualRefresh() { await store.refreshAll({ silent: false }); }

onMounted(async () => {
  document.addEventListener('visibilitychange', store.handleVisibilityChange);
  await store.refreshAll({ silent: false });
  store.startPolling(5000);
  nowTimer = window.setInterval(() => {
    now.value = Date.now();
    if (!store.hasActiveTasks) {
      window.clearInterval(nowTimer);
      nowTimer = undefined;
    }
  }, 1000);
});
onUnmounted(() => {
  document.removeEventListener('visibilitychange', store.handleVisibilityChange);
  store.stopPolling();
  if (nowTimer) window.clearInterval(nowTimer);
});
</script>

<style scoped>
.app-layout { display: flex; min-height: 100vh; background: #f7f9f8; color: #1a3322; }
.main-content { flex: 1; height: 100vh; overflow: auto; min-width: 0; }
.content-header { padding: 20px 40px; background: #fff; border-bottom: 1px solid #e1e6e3; display: flex; justify-content: space-between; align-items: center; gap: 16px; }
.content-header h1 { margin: 0; color: #0f3d24; }
.header-meta { margin: 8px 0 0; color: #667e6e; font-size: 13px; }
.polling-dot { display: inline-block; width: 8px; height: 8px; border-radius: 999px; background: #c5d0c8; margin-right: 6px; }
.polling-dot.active { background: #0f7a3a; box-shadow: 0 0 0 4px rgba(15,122,58,.12); animation: poll-pulse 2s ease-in-out infinite; }
@keyframes poll-pulse { 0%, 100% { box-shadow: 0 0 0 0 rgba(15,122,58,.25); } 50% { box-shadow: 0 0 0 5px rgba(15,122,58,.0); } }

.refresh-btn, .ghost-btn, .retry-btn {
  border: 0; border-radius: 8px; padding: 9px 16px; font-weight: 700; cursor: pointer; font-size: 13px;
}
.refresh-btn { background: #0f3d24; color: #fff; }
.ghost-btn { background: #eef8ea; color: #0f7a3a; }
.retry-btn { background: #fff0dc; color: #8a4b00; padding: 5px 10px; font-size: 12px; }
.refresh-btn:disabled, .ghost-btn:disabled, .retry-btn:disabled { opacity: .55; cursor: not-allowed; }
.refresh-btn:focus-visible, .ghost-btn:focus-visible, .retry-btn:focus-visible { outline: 3px solid rgba(162,242,109,.75); outline-offset: 2px; }

.content-body { padding: 34px; display: flex; flex-direction: column; gap: 28px; }
.metrics-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 16px; }
.metric-card { background: #fff; border: 1px solid #e1e6e3; border-radius: 14px; padding: 20px; box-shadow: 0 8px 22px rgba(15,61,36,.04); }
.metric-card span { display: block; color: #667e6e; font-size: 12px; margin-bottom: 10px; }
.metric-card strong { font-size: 26px; color: #0f3d24; }
.metric-danger { color: #a71d24 !important; }

.observability-section { background: #fff; border: 1px solid #e1e6e3; border-radius: 14px; padding: 22px; box-shadow: 0 8px 22px rgba(15,61,36,.04); }
.section-header { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; margin-bottom: 18px; }
.section-header h3 { margin: 0 0 5px; color: #0f3d24; }
.section-header p { margin: 0; color: #667e6e; font-size: 13px; }
.section-actions { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }

.filter-tabs { display: flex; gap: 4px; }
.filter-tab { border: 1px solid #e1e8e3; background: #fff; color: #667e6e; border-radius: 7px; padding: 5px 10px; font-size: 12px; font-weight: 700; cursor: pointer; display: inline-flex; align-items: center; gap: 5px; transition: all 0.15s; }
.filter-tab:hover { background: #f0f4f1; }
.filter-tab.active { background: #eef8ea; border-color: #0f7a3a; color: #0f7a3a; }
.tab-count { background: rgba(15,122,58,.15); color: #0f7a3a; border-radius: 99px; padding: 0 5px; font-size: 10px; }
.filter-tab.active[data-key="failed"] .tab-count,
.filter-tab[data-key="failed"].active .tab-count { background: rgba(161,29,36,.12); color: #a71d24; }

.tasks-container { display: flex; flex-direction: column; gap: 12px; }
.task-progress-card { border: 1px solid #edf2ee; border-radius: 12px; padding: 14px; transition: border-color 0.2s; }
.task-progress-card.task-active { border-left: 3px solid #1f62b0; }
.task-progress-card.failed, .task-progress-card.error { border-color: #ffd6d6; background: #fff8f8; }
.task-progress-card.done, .task-progress-card.completed { background: #f8fbf8; }

.task-meta { display: flex; justify-content: space-between; align-items: center; gap: 12px; color: #667e6e; font-size: 13px; }
.task-meta-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.task-name { font-weight: 700; color: #1a3322; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 400px; }
.elapsed-label { font-size: 11px; color: #66806e; font-variant-numeric: tabular-nums; }
.stage-tag { padding: 3px 9px; border-radius: 999px; background: #eef8ea; color: #0f7a3a; font-size: 11px; font-weight: 700; white-space: nowrap; }
.stage-tag.failed, .stage-tag.error { background: #fff0f0; color: #a71d24; }
.stage-tag.parsing, .stage-tag.indexing, .stage-tag.running, .stage-tag.processing { background: #eaf3ff; color: #1f5f9f; }
.stage-tag.queued, .stage-tag.pending { background: #fff7dd; color: #8a5a00; }

.progress-bar-wrapper { height: 8px; background: #edf2ee; border-radius: 999px; overflow: hidden; margin: 10px 0 8px; }
.progress-bar-fill { height: 100%; background: linear-gradient(90deg, #0f7a3a, #a2f26d); transition: width .3s ease; }
.progress-bar-fill.bar-active { background: linear-gradient(90deg, #1f62b0, #73b3ff); background-size: 200% 100%; animation: bar-shimmer 1.5s linear infinite; }
@keyframes bar-shimmer { 0% { background-position: 100% 0; } 100% { background-position: -100% 0; } }

.task-foot { display: flex; justify-content: space-between; align-items: center; gap: 12px; color: #667e6e; font-size: 12px; flex-wrap: wrap; }
.task-error { color: #a71d24; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 300px; flex: 1; }

.table-container { overflow: auto; }
table { width: 100%; border-collapse: collapse; min-width: 680px; }
caption { text-align: left; color: #667e6e; font-size: 12px; margin-bottom: 8px; }
th, td { padding: 11px 12px; border-bottom: 1px solid #edf2ee; text-align: left; }
th { color: #667e6e; font-size: 12px; }
td { font-size: 13px; }
.question-text { max-width: 460px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.latency-badge { padding: 2px 7px; border-radius: 6px; font-size: 12px; font-variant-numeric: tabular-nums; font-weight: 700; }
.latency-badge.fast { background: #eef8ea; color: #0f7a3a; }
.latency-badge.medium { background: #fff7dd; color: #8a5a00; }
.latency-badge.slow { background: #fff0f0; color: #a71d24; }
.empty-list, .empty-row { text-align: center; color: #667e6e; padding: 32px; }
.error-banner, .section-error {
  display: flex; justify-content: space-between; gap: 12px; align-items: center;
  background: #fff5f5; color: #9b1c1c; border: 1px solid #ffd6d6; border-radius: 12px; padding: 12px 14px;
}
.section-error { margin-bottom: 16px; }
.error-banner button, .section-error button { border: 0; border-radius: 8px; background: #9b1c1c; color: #fff; font-weight: 700; padding: 6px 10px; cursor: pointer; font-size: 12px; }

@media (max-width: 860px) {
  .app-layout { flex-direction: column; }
  .main-content { height: auto; min-height: calc(100vh - 60px); }
  .content-header { padding: 18px 20px; align-items: flex-start; flex-direction: column; }
  .content-body { padding: 20px; }
  .section-header { flex-direction: column; }
  .section-actions { flex-wrap: wrap; }
  .filter-tabs { flex-wrap: wrap; }
  .task-meta { align-items: flex-start; flex-direction: column; }
  .task-name { max-width: 100%; }
  .refresh-btn, .ghost-btn { width: 100%; }
}
@media (max-width: 520px) {
  .content-body { padding: 16px; }
  .metric-card strong { font-size: 22px; }
  .observability-section { padding: 16px; }
}
</style>
