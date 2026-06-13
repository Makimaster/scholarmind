<template>
  <div class="app-layout">
    <aside class="sidebar">
      <div class="sidebar-header"><h2>文渊 · ScholarMind</h2></div>
      <nav class="nav-menu">
        <router-link to="/library" class="nav-item"><span>📚</span> 论文文献库</router-link>
        <router-link to="/chat" class="nav-item"><span>💬</span> 文献对话调研</router-link>
        <router-link to="/observability" class="nav-item active"><span>📊</span> 系统可观测页</router-link>
        <router-link to="/settings" class="nav-item"><span>⚙️</span> 系统配置中心</router-link>
      </nav>
      <div class="sidebar-footer"><button class="logout-btn" @click="authStore.logout">退出登录</button></div>
    </aside>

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
          <button @click="store.refreshStats()">重试指标</button>
        </div>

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
        </div>

        <section class="observability-section" aria-labelledby="ingestion-heading">
          <div class="section-header">
            <div>
              <h3 id="ingestion-heading">文档解析与入库流水线</h3>
              <p>{{ store.pipelineSummary.active }} 个进行中，{{ store.pipelineSummary.failed }} 个失败，平均进度 {{ store.pipelineSummary.averageProgress }}%</p>
            </div>
            <button class="ghost-btn" :disabled="store.loading.ingestion" @click="store.refreshIngestion()">
              {{ store.loading.ingestion ? '刷新中...' : '刷新任务' }}
            </button>
          </div>
          <div v-if="store.errors.ingestion" class="section-error" role="alert">
            <span>{{ store.errors.ingestion }}</span>
            <button @click="store.refreshIngestion()">重试加载</button>
          </div>
          <div v-if="store.loading.ingestion && !store.ingestionTasks.length" class="empty-list">正在加载入库任务...</div>
          <div v-else-if="store.ingestionTasks.length" class="tasks-container" aria-live="polite">
            <article v-for="task in store.ingestionTasks" :key="task.id" class="task-progress-card">
              <div class="task-meta">
                <span class="task-name">📄 {{ task.title || task.file_name || `任务 ${task.id}` }}</span>
                <span :class="['stage-tag', normalizedStage(task)]">{{ stageLabel(task.stage || task.status) }}</span>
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
                <div class="progress-bar-fill" :style="{ width: `${progressValue(task.progress)}%` }"></div>
              </div>
              <div class="task-foot">
                <span>{{ progressValue(task.progress) }}% 已完成</span>
                <span v-if="task.error_msg || task.error" class="task-error">错误：{{ task.error_msg || task.error }}</span>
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
          <div v-else class="empty-list">目前没有入库任务。</div>
        </section>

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
            <button @click="store.refreshQueryLogs()">重试加载</button>
          </div>
          <div class="table-container">
            <table>
              <caption>最近的问答检索日志</caption>
              <thead>
                <tr><th scope="col">提问</th><th scope="col">响应时间</th><th scope="col">Prompt</th><th scope="col">Completion</th><th scope="col">时间</th></tr>
              </thead>
              <tbody>
                <tr v-if="store.loading.queryLogs && !store.queryLogs.length"><td colspan="5" class="empty-row">正在加载查询日志...</td></tr>
                <tr v-for="log in store.queryLogs" :key="log.id">
                  <td class="question-text" :title="log.question">{{ log.question }}</td>
                  <td>{{ log.latency_ms }} ms</td>
                  <td>{{ log.prompt_tokens }}</td>
                  <td>{{ log.completion_tokens }}</td>
                  <td>{{ formatTime(log.created_at) }}</td>
                </tr>
                <tr v-if="!store.loading.queryLogs && !store.queryLogs.length"><td colspan="5" class="empty-row">暂无查询日志</td></tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue';
import type { IngestionTask } from '../api';
import { useAuthStore } from '../stores/auth';
import { useObservabilityStore } from '../stores/observability';

const authStore = useAuthStore();
const store = useObservabilityStore();

const stageMap: Record<string, string> = {
  queued: '排队中',
  parsing: '解析中',
  indexing: '索引中',
  done: '完成',
  completed: '完成',
  failed: '失败',
  pending: '等待中',
  running: '运行中',
  processing: '处理中',
};
const failedStages = new Set(['failed', 'error']);

function stageLabel(stage?: string) { return stageMap[stage || ''] || stage || '未知'; }
function normalizedStage(task: IngestionTask) { return String(task.stage || task.status || '').toLowerCase(); }
function isFailed(task: IngestionTask) { return failedStages.has(normalizedStage(task)) || failedStages.has(String(task.status || '').toLowerCase()); }
function progressValue(value?: number) { return Math.max(0, Math.min(100, Math.round(Number(value || 0)))); }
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
});
onUnmounted(() => {
  document.removeEventListener('visibilitychange', store.handleVisibilityChange);
  store.stopPolling();
});
</script>

<style scoped>
.app-layout{display:flex;min-height:100vh;background:#f7f9f8;color:#1a3322}.sidebar{width:260px;background:#0f3d24;color:#fff;display:flex;flex-direction:column;flex-shrink:0}.sidebar-header{padding:30px 24px;border-bottom:1px solid rgba(255,255,255,.1)}.sidebar-header h2{margin:0;font-size:20px;background:linear-gradient(135deg,#a2f26d,#fff);-webkit-background-clip:text;-webkit-text-fill-color:transparent}.nav-menu{flex:1;padding:24px 16px;display:flex;flex-direction:column;gap:10px}.nav-item{display:flex;gap:12px;padding:12px 16px;color:rgba(255,255,255,.75);text-decoration:none;font-weight:700;border-radius:8px}.nav-item:hover,.nav-item.active{color:#fff;background:rgba(255,255,255,.12)}.sidebar-footer{padding:24px 16px;border-top:1px solid rgba(255,255,255,.1)}.logout-btn{width:100%;padding:10px;background:transparent;color:rgba(255,255,255,.7);border:1px solid rgba(255,255,255,.2);border-radius:8px;cursor:pointer}.main-content{flex:1;height:100vh;overflow:auto}.content-header{padding:20px 40px;background:#fff;border-bottom:1px solid #e1e6e3;display:flex;justify-content:space-between;align-items:center;gap:16px}.content-header h1{margin:0;color:#0f3d24}.header-meta{margin:8px 0 0;color:#667e6e;font-size:13px}.polling-dot{display:inline-block;width:8px;height:8px;border-radius:999px;background:#c5d0c8;margin-right:6px}.polling-dot.active{background:#0f7a3a;box-shadow:0 0 0 4px rgba(15,122,58,.12)}.refresh-btn,.ghost-btn,.retry-btn{border:0;background:#0f3d24;color:#fff;border-radius:10px;padding:10px 16px;font-weight:800;cursor:pointer}.ghost-btn{background:#eef8ea;color:#0f7a3a}.retry-btn{padding:6px 10px;font-size:12px;background:#fff0dc;color:#8a4b00}.refresh-btn:disabled,.ghost-btn:disabled,.retry-btn:disabled{opacity:.55;cursor:not-allowed}.refresh-btn:focus-visible,.ghost-btn:focus-visible,.retry-btn:focus-visible,.logout-btn:focus-visible{outline:3px solid rgba(162,242,109,.75);outline-offset:2px}.content-body{padding:34px;display:flex;flex-direction:column;gap:28px}.metrics-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:18px}.metric-card{background:#fff;border:1px solid #e1e6e3;border-radius:14px;padding:20px;box-shadow:0 8px 22px rgba(15,61,36,.04)}.metric-card span{display:block;color:#667e6e;font-size:13px;margin-bottom:10px}.metric-card strong{font-size:26px;color:#0f3d24}.observability-section{background:#fff;border:1px solid #e1e6e3;border-radius:14px;padding:22px;box-shadow:0 8px 22px rgba(15,61,36,.04)}.section-header{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:18px}.section-header h3{margin:0 0 6px}.section-header p{margin:0;color:#667e6e;font-size:13px}.tasks-container{display:flex;flex-direction:column;gap:14px}.task-progress-card{border:1px solid #edf2ee;border-radius:12px;padding:14px}.task-meta,.task-foot{display:flex;justify-content:space-between;align-items:center;gap:12px;color:#667e6e;font-size:13px;flex-wrap:wrap}.task-name{font-weight:800;color:#1a3322}.stage-tag{padding:4px 10px;border-radius:999px;background:#eef8ea;color:#0f7a3a}.stage-tag.failed,.stage-tag.error{background:#fff0f0;color:#a71d24}.progress-bar-wrapper{height:9px;background:#edf2ee;border-radius:999px;overflow:hidden;margin:12px 0}.progress-bar-fill{height:100%;background:linear-gradient(90deg,#0f7a3a,#a2f26d);transition:width .25s ease}.task-error{color:#a71d24}.table-container{overflow:auto}table{width:100%;border-collapse:collapse;min-width:760px}caption{text-align:left;color:#667e6e;font-size:12px;margin-bottom:8px}th,td{padding:12px;border-bottom:1px solid #edf2ee;text-align:left}th{color:#667e6e;font-size:12px}.question-text{max-width:520px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.empty-list,.empty-row{text-align:center;color:#667e6e;padding:24px}.error-banner,.section-error{display:flex;justify-content:space-between;gap:12px;align-items:center;background:#fff5f5;color:#9b1c1c;border:1px solid #ffd6d6;border-radius:12px;padding:12px 14px}.section-error{margin-bottom:14px}.error-banner button,.section-error button{border:0;border-radius:8px;background:#9b1c1c;color:#fff;font-weight:800;padding:7px 10px;cursor:pointer}
@media (max-width: 860px){.app-layout{flex-direction:column}.sidebar{width:100%;min-height:auto}.nav-menu{flex-direction:row;overflow:auto;padding:12px}.sidebar-footer{display:none}.main-content{height:auto;min-height:100vh}.content-header{padding:18px 20px;align-items:flex-start;flex-direction:column}.content-body{padding:20px}.section-header{flex-direction:column}.task-meta,.task-foot{align-items:flex-start;flex-direction:column}.refresh-btn,.ghost-btn{width:100%}}
@media (max-width: 520px){.content-body{padding:16px}.metric-card strong{font-size:22px}.observability-section{padding:16px}}
</style>
