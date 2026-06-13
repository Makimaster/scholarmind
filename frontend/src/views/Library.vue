<template>
  <div class="app-layout">
    <SidebarNav />

    <main class="main-content">
      <header class="content-header">
        <div>
          <h1>论文文献库</h1>
          <p class="header-meta">
            <span :class="['polling-dot', { active: Boolean(refreshTimer || batchTimer) }]"></span>
            {{ refreshTimer || batchTimer ? '正在跟踪入库状态' : '等待新的上传任务' }}
            <span v-if="lastPapersUpdated"> · 列表更新于 {{ formatBeijingTime(lastPapersUpdated) }}</span>
          </p>
        </div>
        <button class="refresh-btn" :disabled="isLoadingPapers || isLoadingFolders" @click="refreshLibrary">
          {{ isLoadingPapers || isLoadingFolders ? '刷新中...' : '刷新文献库' }}
        </button>
      </header>

      <div class="content-body">
        <div v-if="papersError || foldersError" class="error-banner" role="alert">
          <span>{{ papersError || foldersError }}</span>
          <button @click="refreshLibrary">重试加载</button>
        </div>

        <div class="control-panel">
          <div class="folders-section">
            <div class="section-title">
              <h3>文献文件夹</h3>
              <button @click="createFolder" class="add-folder-btn">
                <svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" aria-hidden="true" width="12" height="12">
                  <line x1="6" y1="2" x2="6" y2="10"/>
                  <line x1="2" y1="6" x2="10" y2="6"/>
                </svg>
                新建
              </button>
            </div>
            <ul class="folder-list" aria-label="文献文件夹列表">
              <li :class="{ active: selectedFolderId === null }" class="folder-item">
                <button class="folder-select-btn" @click="selectedFolderId = null">
                  <span class="folder-label">
                    <svg viewBox="0 0 14 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" width="14" height="12" aria-hidden="true">
                      <path d="M1 3a1 1 0 011-1h3.5L7 4h6a1 1 0 011 1v6a1 1 0 01-1 1H2a1 1 0 01-1-1V3z"/>
                    </svg>
                    全部文献
                  </span>
                  <span class="folder-count">{{ papers.length }}</span>
                </button>
              </li>
              <li
                v-for="folder in folders"
                :key="folder.id"
                :class="{ active: selectedFolderId === folder.id }"
                class="folder-item"
              >
                <button class="folder-select-btn" @click="selectedFolderId = folder.id">
                  <span class="folder-label">
                    <svg viewBox="0 0 14 12" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" width="14" height="12" aria-hidden="true">
                      <path d="M1 3a1 1 0 011-1h3.5L7 4h6a1 1 0 011 1v6a1 1 0 01-1 1H2a1 1 0 01-1-1V3z"/>
                    </svg>
                    {{ folder.name }}
                  </span>
                  <span class="folder-count">{{ folder.paper_count }}</span>
                </button>
                <button
                  class="delete-folder-btn"
                  @click.stop="confirmDeleteFolder(folder)"
                  :aria-label="`删除文件夹 ${folder.name}`"
                >
                  <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" width="13" height="13" aria-hidden="true">
                    <path d="M1 3h12M4.5 3V1.5a.5.5 0 01.5-.5h4a.5.5 0 01.5.5V3M5.5 6v5m3-5v5M2 3l.8 9a1 1 0 001 .9h6.4a1 1 0 001-.9L12 3"/>
                  </svg>
                </button>
              </li>
              <li v-if="!folders.length && !isLoadingFolders" class="empty-list-item">暂无文件夹</li>
            </ul>
          </div>

          <div
            class="upload-section"
            :class="{ dragging: isDragging, busy: isUploading }"
            role="button"
            tabindex="0"
            aria-label="上传 PDF 论文"
            @dragover.prevent="isDragging = true"
            @dragleave.prevent="isDragging = false"
            @drop.prevent="handleDrop"
            @click="triggerFileSelect"
            @keydown.enter.prevent="triggerFileSelect"
            @keydown.space.prevent="triggerFileSelect"
          >
            <div class="upload-box">
              <div class="upload-icon-wrap">
                <svg v-if="!isUploading" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" width="32" height="32" aria-hidden="true">
                  <path d="M12 3v14M6 8l6-5 6 5"/>
                  <path d="M3 19h18"/>
                </svg>
                <svg v-else viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" width="32" height="32" class="spin" aria-hidden="true">
                  <path d="M12 2v4M12 18v4M4.93 4.93l2.83 2.83M16.24 16.24l2.83 2.83M2 12h4M18 12h4M4.93 19.07l2.83-2.83M16.24 7.76l2.83-2.83"/>
                </svg>
              </div>
              <p>{{ isUploading ? '正在上传 PDF 文件...' : '将 PDF 论文拖拽至此上传' }}</p>
              <span class="upload-sub">
                {{ isUploading ? `${uploadProgress}% 文件传输完成` : (selectedFolderId ? `上传到当前文件夹` : '或点击此处选择文件') }}
              </span>
              <input
                type="file"
                ref="fileInputRef"
                @change="handleFileSelect"
                multiple
                accept=".pdf"
                style="display: none"
              />
            </div>
          </div>
        </div>

        <!-- Batch tracking panel -->
        <section v-if="uploadBatch && !batchDismissed" class="batch-section" :class="{ 'batch-done': isBatchAllSuccess }" aria-labelledby="batch-heading" aria-live="polite">
          <div class="batch-header">
            <div>
              <h3 id="batch-heading">
                <span v-if="isBatchAllSuccess" class="batch-status-icon success">
                  <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="15" height="15" aria-hidden="true">
                    <path d="M3 8l3.5 3.5L13 5"/>
                  </svg>
                </span>
                <span v-else class="batch-status-icon active-pulse"></span>
                批次追踪 #{{ uploadBatch.batchId.slice(0, 8) }}
              </h3>
              <p>{{ batchStatusLabel }}{{ isBatchAllSuccess ? ` · ${completedBatchTasks} 篇文献已就绪` : ` · ${ingestAverageProgress}% 平均进度` }}</p>
            </div>
            <div class="batch-header-actions">
              <button v-if="isBatchAllSuccess && batchDismissCountdown !== null" class="ghost-btn" @click="dismissBatch">
                关闭 ({{ batchDismissCountdown }}s)
              </button>
              <button v-else class="ghost-btn" :disabled="batchPollingInFlight" @click="refreshBatchStatus(false)">
                {{ batchPollingInFlight ? '同步中...' : '立即同步' }}
              </button>
            </div>
          </div>

          <div v-if="uploadError || uploadBatch.error" class="section-error" role="alert">
            {{ uploadError || uploadBatch.error }}
          </div>

          <div class="batch-progress-grid">
            <div class="batch-progress-card">
              <span>文件传输</span>
              <strong>{{ uploadProgress }}%</strong>
              <ProgressBar label="文件上传进度" :value="uploadProgress" />
            </div>
            <div class="batch-progress-card">
              <span>解析 / 索引</span>
              <strong>{{ ingestAverageProgress }}%</strong>
              <ProgressBar label="后端入库进度" :value="ingestAverageProgress" variant="ingest" />
            </div>
            <div class="batch-progress-card">
              <span>任务完成</span>
              <strong>{{ uploadBatch.batch?.completed_tasks ?? completedBatchTasks }} / {{ uploadBatch.batch?.total_tasks ?? uploadBatch.taskIds.length }}</strong>
              <small>{{ uploadBatch.batch?.failed_tasks ?? failedBatchTasks }} 个失败</small>
            </div>
          </div>

          <div v-if="uploadBatch.ingestTasks.length" class="batch-task-list">
            <article v-for="task in uploadBatch.ingestTasks" :key="task.id" :class="['batch-task-card', normalizedState(task)]">
              <div class="task-meta">
                <span class="task-name">{{ task.title || task.file_name || `任务 ${task.id}` }}</span>
                <div class="task-meta-right">
                  <span v-if="isActiveTask(task) && elapsedLabel(task.started_at || task.created_at)" class="elapsed-label">
                    {{ elapsedLabel(task.started_at || task.created_at) }}
                  </span>
                  <span :class="['status-badge', normalizedState(task)]">{{ statusMap[task.stage || task.status] || task.stage || task.status || '未知' }}</span>
                </div>
              </div>
              <ProgressBar :label="`${task.title || task.file_name} 入库进度`" :value="progressValue(task.progress)" variant="ingest" />
              <div class="task-foot">
                <span>{{ progressValue(task.progress) }}%</span>
                <span>{{ formatBeijingTime(task.updated_at || task.started_at || task.created_at) }}</span>
                <span v-if="task.error_msg || task.error" class="task-error" :title="task.error_msg || task.error || undefined">{{ task.error_msg || task.error }}</span>
                <button
                  v-if="isFailedTask(task)"
                  class="retry-btn"
                  :disabled="retryingTaskId === task.id"
                  @click="retryBatchTask(task.id)"
                >
                  {{ retryingTaskId === task.id ? '重试中...' : '重试任务' }}
                </button>
              </div>
            </article>
          </div>
          <div v-else class="empty-row">等待后端创建解析任务...</div>
        </section>

        <!-- Papers list -->
        <div class="papers-section">
          <div class="table-header">
            <div>
              <h3>论文列表</h3>
              <p v-if="isLoadingPapers && !papers.length" class="table-subtitle">正在加载论文...</p>
            </div>
            <div class="search-box">
              <svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" width="14" height="14" class="search-icon" aria-hidden="true">
                <circle cx="6.5" cy="6.5" r="4.5"/>
                <line x1="10.5" y1="10.5" x2="14" y2="14"/>
              </svg>
              <input
                type="text"
                v-model="searchQuery"
                placeholder="搜索论文标题 / 作者..."
                aria-label="搜索论文标题或作者"
              />
            </div>
          </div>
          <div class="table-container">
            <table>
              <thead>
                <tr>
                  <th scope="col">论文标题</th>
                  <th scope="col">作者</th>
                  <th scope="col">年份</th>
                  <th scope="col">解析状态</th>
                  <th scope="col">入库时间</th>
                  <th scope="col">操作</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="paper in filteredPapers" :key="paper.id">
                  <td>
                    <button class="paper-title-btn" @click="openPaper(paper)">{{ paper.title }}</button>
                  </td>
                  <td>{{ formatAuthors(paper.authors) }}</td>
                  <td>{{ paper.year || '-' }}</td>
                  <td>
                    <span :class="['status-badge', normalizedPaperStatus(paper.status)]">{{ statusMap[paper.status] || paper.status }}</span>
                  </td>
                  <td>{{ formatBeijingTime(paper.updated_at || paper.created_at) }}</td>
                  <td>
                    <button class="delete-btn" @click="confirmDeletePaper(paper)" :aria-label="`删除论文 ${paper.title}`">
                      <svg viewBox="0 0 14 14" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" width="13" height="13" aria-hidden="true">
                        <path d="M1 3h12M4.5 3V1.5a.5.5 0 01.5-.5h4a.5.5 0 01.5.5V3M5.5 6v5m3-5v5M2 3l.8 9a1 1 0 001 .9h6.4a1 1 0 001-.9L12 3"/>
                      </svg>
                    </button>
                  </td>
                </tr>
                <tr v-if="!filteredPapers.length">
                  <td colspan="6" class="empty-row">{{ isLoadingPapers ? '正在加载文献数据...' : '暂无文献数据' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </main>

    <!-- Create folder modal -->
    <div v-if="showFolderModal" class="modal-overlay" @click.self="showFolderModal = false">
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="create-folder-heading">
        <div class="modal-header">
          <h3 id="create-folder-heading">新建文献文件夹</h3>
          <button @click="showFolderModal = false" class="close-modal-btn" aria-label="关闭">×</button>
        </div>
        <div class="modal-body">
          <div class="form-group">
            <label for="new-folder-name">文件夹名称</label>
            <input
              id="new-folder-name"
              type="text"
              v-model="newFolderName"
              placeholder="请输入文件夹名称..."
              ref="newFolderInputRef"
              @keyup.enter="submitCreateFolder"
            />
          </div>
        </div>
        <div class="modal-footer">
          <button @click="showFolderModal = false" class="btn-secondary">取消</button>
          <button @click="submitCreateFolder" class="btn-primary" :disabled="!newFolderName.trim()">确定</button>
        </div>
      </div>
    </div>

    <!-- Confirm modal -->
    <div v-if="confirmModal.show" class="modal-overlay" @click.self="closeConfirmModal(false)">
      <div class="modal-card" role="dialog" aria-modal="true" aria-labelledby="confirm-heading">
        <div class="modal-header">
          <h3 id="confirm-heading">{{ confirmModal.title }}</h3>
          <button @click="closeConfirmModal(false)" class="close-modal-btn" aria-label="关闭">×</button>
        </div>
        <div class="modal-body"><p>{{ confirmModal.message }}</p></div>
        <div class="modal-footer">
          <button @click="closeConfirmModal(false)" class="btn-secondary">取消</button>
          <button @click="closeConfirmModal(true)" class="btn-danger">确定</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, defineComponent, h, nextTick, onMounted, onUnmounted, ref } from 'vue';
import type { AxiosProgressEvent } from 'axios';
import { useRouter } from 'vue-router';
import { foldersApi, ingestApi, paperApi, type Folder, type IngestBatchProgress, type IngestionTask, type Paper } from '../api';
import { useAuthStore } from '../stores/auth';
import SidebarNav from '../components/SidebarNav.vue';

const router = useRouter();
useAuthStore();

const isDragging = ref(false);
const isLoadingPapers = ref(false);
const isLoadingFolders = ref(false);
const isUploading = ref(false);
const pollingInFlight = ref(false);
const batchPollingInFlight = ref(false);
const retryingTaskId = ref<string | null>(null);
const papersError = ref<string | null>(null);
const foldersError = ref<string | null>(null);
const uploadError = ref<string | null>(null);
const lastPapersUpdated = ref<string | null>(null);
const uploadProgress = ref(0);
const fileInputRef = ref<HTMLInputElement | null>(null);
const searchQuery = ref('');
const selectedFolderId = ref<string | null>(null);
const folders = ref<Folder[]>([]);
const papers = ref<Paper[]>([]);
const showFolderModal = ref(false);
const newFolderName = ref('');
const newFolderInputRef = ref<HTMLInputElement | null>(null);
const confirmModal = ref({ show: false, title: '', message: '', onConfirm: null as (() => void | Promise<void>) | null });
const batchDismissed = ref(false);
const batchDismissCountdown = ref<number | null>(null);
let dismissTimer: number | undefined;

const uploadBatch = ref<{
  batchId: string;
  taskIds: string[];
  status: string;
  error: string | null;
  createdAt: string;
  batch: IngestBatchProgress | null;
  ingestTasks: IngestionTask[];
} | null>(null);

const statusMap: Record<string, string> = {
  queued: '排队中', pending: '等待中', parsing: '解析中', indexing: '索引中',
  running: '运行中', processing: '处理中', done: '就绪', completed: '就绪',
  failed: '失败', error: '失败',
};
const activeStatuses = new Set(['queued', 'pending', 'parsing', 'indexing', 'running', 'processing']);
const terminalStatuses = new Set(['done', 'completed', 'failed', 'error']);
const failedStatuses = new Set(['failed', 'error']);
let refreshTimer: number | undefined;
let batchTimer: number | undefined;
let nowTimer: number | undefined;
const now = ref(Date.now());

const ProgressBar = defineComponent({
  name: 'ProgressBar',
  props: {
    label: { type: String, required: true },
    value: { type: Number, required: true },
    variant: { type: String, default: 'default' },
  },
  setup(props) {
    return () => {
      const val = progressValue(props.value);
      return h('div', {
        class: 'progress-bar-wrapper',
        role: 'progressbar',
        'aria-label': props.label,
        'aria-valuemin': '0',
        'aria-valuemax': '100',
        'aria-valuenow': String(val),
        'aria-valuetext': `${val}%`,
      }, [h('div', { class: `progress-bar-fill ${props.variant}`, style: { width: `${val}%` } })]);
    };
  },
});

const filteredPapers = computed(() => papers.value.filter((paper) => {
  if (selectedFolderId.value && paper.folder_id !== selectedFolderId.value) return false;
  const query = searchQuery.value.toLowerCase();
  if (!query) return true;
  return paper.title?.toLowerCase().includes(query) || formatAuthors(paper.authors).toLowerCase().includes(query);
}));

const ingestAverageProgress = computed(() => {
  const tasks = uploadBatch.value?.ingestTasks || [];
  if (!tasks.length) return terminalStatuses.has(uploadBatch.value?.status || '') ? 100 : 0;
  return Math.round(tasks.reduce((sum, task) => sum + progressValue(task.progress), 0) / tasks.length);
});
const completedBatchTasks = computed(() => (uploadBatch.value?.ingestTasks || []).filter(t => ['done', 'completed'].includes(normalizedState(t))).length);
const failedBatchTasks = computed(() => (uploadBatch.value?.ingestTasks || []).filter(isFailedTask).length);
const batchStatusLabel = computed(() => statusMap[uploadBatch.value?.status || ''] || uploadBatch.value?.status || '处理中');
const isBatchAllSuccess = computed(() => {
  const b = uploadBatch.value;
  if (!b) return false;
  if (!isBatchTerminal()) return false;
  return failedBatchTasks.value === 0;
});

function errorMessage(error: unknown): string {
  if (typeof error === 'object' && error !== null && 'response' in error) {
    const r = (error as { response?: { data?: { detail?: string; message?: string } } }).response;
    return r?.data?.detail || r?.data?.message || '请求失败，请稍后重试。';
  }
  if (error instanceof Error) return error.message;
  return '请求失败，请稍后重试。';
}
function formatAuthors(authors: unknown): string {
  if (!authors) return '未知';
  if (Array.isArray(authors)) return authors.join(', ');
  if (typeof authors === 'string') {
    try {
      const parsed = JSON.parse(authors);
      return Array.isArray(parsed) ? parsed.join(', ') : authors;
    } catch { return authors; }
  }
  return String(authors);
}
function normalizedPaperStatus(status?: string) { return String(status || '').toLowerCase(); }
function normalizedState(task: IngestionTask) { return String(task.stage || task.status || '').toLowerCase(); }
function isActiveTask(task: IngestionTask) { return activeStatuses.has(normalizedState(task)); }
function isFailedTask(task: IngestionTask) { return failedStatuses.has(normalizedState(task)) || failedStatuses.has(String(task.status || '').toLowerCase()); }
function progressValue(value?: number) { return Math.max(0, Math.min(100, Math.round(Number(value || 0)))); }
function parseBackendTime(value: string) {
  if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?$/.test(value)) return new Date(`${value}Z`);
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(value)) return new Date(`${value.replace(' ', 'T')}Z`);
  return new Date(value);
}
function formatBeijingTime(value?: string | null) {
  if (!value) return '-';
  const date = parseBackendTime(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat('zh-CN', {
    timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  }).format(date);
}
function elapsedLabel(dateStr?: string | null): string {
  if (!dateStr) return '';
  const ms = now.value - parseBackendTime(dateStr).getTime();
  if (ms < 0) return '';
  const secs = Math.floor(ms / 1000);
  if (secs < 60) return `${secs}s`;
  const mins = Math.floor(secs / 60);
  return `${mins}m ${secs % 60}s`;
}

function startNowTimer() {
  if (nowTimer) return;
  nowTimer = window.setInterval(() => { now.value = Date.now(); }, 1000);
}
function stopNowTimer() {
  if (nowTimer) { window.clearInterval(nowTimer); nowTimer = undefined; }
}

function scheduleDismiss() {
  if (dismissTimer) return;
  batchDismissCountdown.value = 8;
  dismissTimer = window.setInterval(() => {
    if (batchDismissCountdown.value === null) return;
    batchDismissCountdown.value--;
    if (batchDismissCountdown.value <= 0) dismissBatch();
  }, 1000);
}
function dismissBatch() {
  batchDismissed.value = true;
  batchDismissCountdown.value = null;
  if (dismissTimer) { window.clearInterval(dismissTimer); dismissTimer = undefined; }
  stopNowTimer();
}

async function loadPapers(options: { silent?: boolean } = {}) {
  if (options.silent && pollingInFlight.value) return;
  pollingInFlight.value = true;
  if (!options.silent) isLoadingPapers.value = true;
  try {
    papers.value = await paperApi.list();
    papersError.value = null;
    lastPapersUpdated.value = new Date().toISOString();
  } catch (error) {
    papersError.value = errorMessage(error);
  } finally {
    pollingInFlight.value = false;
    isLoadingPapers.value = false;
  }
}
async function loadFolders(options: { silent?: boolean } = {}) {
  if (!options.silent) isLoadingFolders.value = true;
  try {
    folders.value = await foldersApi.list();
    foldersError.value = null;
  } catch (error) {
    foldersError.value = errorMessage(error);
  } finally {
    isLoadingFolders.value = false;
  }
}
async function loadData(options: { silent?: boolean } = {}) {
  await Promise.all([loadPapers(options), loadFolders(options)]);
}
async function refreshLibrary() {
  restartRefreshPollingDelay();
  await loadData({ silent: false });
  if (hasActivePapers()) startRefreshPolling();
}
function stopRefreshPolling() {
  if (refreshTimer) window.clearInterval(refreshTimer);
  refreshTimer = undefined;
}
function hasActivePapers() {
  return papers.value.some(p => activeStatuses.has(normalizedPaperStatus(p.status)));
}
function startRefreshPolling() {
  stopRefreshPolling();
  refreshTimer = window.setInterval(async () => {
    if (document.visibilityState === 'hidden') return stopRefreshPolling();
    await loadPapers({ silent: true });
    if (!hasActivePapers()) stopRefreshPolling();
  }, 3000);
}
function restartRefreshPollingDelay() {
  if (refreshTimer) startRefreshPolling();
}
function stopBatchPolling() {
  if (batchTimer) window.clearInterval(batchTimer);
  batchTimer = undefined;
}
function startBatchPolling() {
  stopBatchPolling();
  batchTimer = window.setInterval(() => {
    if (document.visibilityState === 'hidden') return stopBatchPolling();
    void refreshBatchStatus(true);
  }, 3000);
}
function isBatchTerminal() {
  const batch = uploadBatch.value;
  if (!batch) return true;
  if (terminalStatuses.has(String(batch.batch?.status || batch.status).toLowerCase())) return true;
  if (batch.ingestTasks.length && batch.ingestTasks.every(t => terminalStatuses.has(normalizedState(t)) || terminalStatuses.has(String(t.status || '').toLowerCase()))) return true;
  return false;
}
async function refreshBatchStatus(silent = true) {
  const batch = uploadBatch.value;
  if (!batch || (silent && batchPollingInFlight.value)) return;
  batchPollingInFlight.value = true;
  try {
    const [batchProgress, tasks] = await Promise.all([
      ingestApi.batch(batch.batchId),
      ingestApi.tasks({ batch_id: batch.batchId }),
    ]);
    batch.batch = batchProgress;
    batch.status = batchProgress.status;
    batch.ingestTasks = tasks;
    batch.error = null;
    if (isBatchTerminal()) {
      stopBatchPolling();
      stopNowTimer();
      await loadPapers({ silent: true });
      if (hasActivePapers()) startRefreshPolling();
      if (isBatchAllSuccess.value) scheduleDismiss();
    }
  } catch (error) {
    batch.error = errorMessage(error);
  } finally {
    batchPollingInFlight.value = false;
  }
}
function toBackendFolderId(value: string | null): number | null {
  if (value === null || value === '') return null;
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed > 0 ? parsed : null;
}
function triggerFileSelect() {
  if (!isUploading.value) fileInputRef.value?.click();
}
function createFolder() {
  newFolderName.value = '';
  showFolderModal.value = true;
  nextTick(() => newFolderInputRef.value?.focus());
}
async function submitCreateFolder() {
  const name = newFolderName.value.trim();
  if (!name) return;
  await foldersApi.create({ name });
  showFolderModal.value = false;
  await loadFolders({ silent: false });
}
function confirmDeleteFolder(folder: Folder) {
  confirmModal.value = {
    show: true,
    title: '删除文献文件夹',
    message: `确定要删除文件夹 "${folder.name}" 吗？文件夹中的文献不会被删除。`,
    onConfirm: async () => {
      await foldersApi.delete(folder.id);
      if (selectedFolderId.value === folder.id) selectedFolderId.value = null;
      await loadData({ silent: false });
    },
  };
}
function confirmDeletePaper(paper: Paper) {
  confirmModal.value = {
    show: true,
    title: '删除文献',
    message: `确定要删除 "${paper.title}" 吗？内容将被彻底清除，不可恢复。`,
    onConfirm: async () => {
      await paperApi.delete(paper.id);
      await loadData({ silent: false });
    },
  };
}
async function closeConfirmModal(isConfirmed: boolean) {
  const onConfirm = confirmModal.value.onConfirm;
  confirmModal.value.show = false;
  if (isConfirmed && onConfirm) await onConfirm();
}
function handleDrop(event: DragEvent) {
  isDragging.value = false;
  if (event.dataTransfer?.files) void uploadFiles(event.dataTransfer.files);
}
function handleFileSelect(event: Event) {
  const target = event.target as HTMLInputElement;
  if (target.files) void uploadFiles(target.files);
  target.value = '';
}
async function uploadFiles(files: FileList) {
  const pdfFiles = Array.from(files).filter(f => f.type === 'application/pdf' || f.name.toLowerCase().endsWith('.pdf'));
  if (!pdfFiles.length) { uploadError.value = '请选择 PDF 文件上传。'; return; }
  isUploading.value = true;
  uploadError.value = null;
  uploadProgress.value = 0;
  batchDismissed.value = false;
  batchDismissCountdown.value = null;
  if (dismissTimer) { window.clearInterval(dismissTimer); dismissTimer = undefined; }
  stopRefreshPolling();
  try {
    const response = await paperApi.upload(pdfFiles, toBackendFolderId(selectedFolderId.value), (event: AxiosProgressEvent) => {
      if (!event.total) return;
      uploadProgress.value = progressValue((event.loaded / event.total) * 100);
    });
    uploadProgress.value = 100;
    uploadBatch.value = {
      batchId: response.batch_id,
      taskIds: response.tasks,
      status: 'queued',
      error: null,
      createdAt: new Date().toISOString(),
      batch: null,
      ingestTasks: [],
    };
    startNowTimer();
    await refreshBatchStatus(false);
    if (!isBatchTerminal()) startBatchPolling();
    await loadPapers({ silent: true });
    if (hasActivePapers()) startRefreshPolling();
  } catch (error) {
    uploadError.value = errorMessage(error);
  } finally {
    isUploading.value = false;
  }
}
async function retryBatchTask(taskId: string) {
  retryingTaskId.value = taskId;
  uploadError.value = null;
  try {
    await ingestApi.retryTask(taskId);
    if (uploadBatch.value) uploadBatch.value.status = 'queued';
    batchDismissed.value = false;
    await refreshBatchStatus(false);
    startBatchPolling();
    startNowTimer();
  } catch (error) {
    uploadError.value = errorMessage(error);
  } finally {
    retryingTaskId.value = null;
  }
}
function openPaper(paper: Paper) {
  router.push({ path: '/chat', query: { paperId: paper.id } });
}
async function handleVisibilityChange() {
  if (document.visibilityState === 'hidden') {
    stopRefreshPolling(); stopBatchPolling();
    return;
  }
  await loadData({ silent: false });
  if (uploadBatch.value && !isBatchTerminal()) {
    await refreshBatchStatus(false);
    startBatchPolling();
    startNowTimer();
  }
  if (hasActivePapers()) startRefreshPolling();
}

onMounted(async () => {
  document.addEventListener('visibilitychange', handleVisibilityChange);
  await loadData({ silent: false });
  if (hasActivePapers()) startRefreshPolling();
});
onUnmounted(() => {
  document.removeEventListener('visibilitychange', handleVisibilityChange);
  stopRefreshPolling();
  stopBatchPolling();
  stopNowTimer();
  if (dismissTimer) window.clearInterval(dismissTimer);
});
</script>

<style scoped>
.app-layout { display: flex; min-height: 100vh; background: #f7f9f8; color: #1a3322; }
.main-content { flex: 1; height: 100vh; overflow: auto; min-width: 0; }
.content-header { padding: 20px 40px; background: #fff; border-bottom: 1px solid #e1e6e3; display: flex; justify-content: space-between; align-items: center; gap: 16px; }
.content-header h1 { margin: 0; color: #0f3d24; }
.header-meta, .table-subtitle { margin: 8px 0 0; color: #667e6e; font-size: 13px; }
.polling-dot { display: inline-block; width: 8px; height: 8px; border-radius: 999px; background: #c5d0c8; margin-right: 6px; }
.polling-dot.active { background: #0f7a3a; box-shadow: 0 0 0 4px rgba(15,122,58,.12); }
.content-body { padding: 34px; display: flex; flex-direction: column; gap: 28px; }
.control-panel { display: flex; gap: 24px; }

.folders-section, .papers-section, .batch-section {
  background: #fff;
  border: 1px solid #e1e6e3;
  border-radius: 14px;
  padding: 20px;
  box-shadow: 0 8px 22px rgba(15,61,36,.04);
}
.folders-section, .upload-section { flex: 1; }
.section-title, .table-header, .task-meta, .task-foot {
  display: flex; justify-content: space-between; align-items: center; gap: 12px;
}
.section-title h3, .papers-section h3 { margin: 0; color: #0f3d24; font-size: 15px; }

.add-folder-btn, .refresh-btn, .ghost-btn, .retry-btn, .btn-primary, .btn-danger, .btn-secondary {
  border: 0; border-radius: 8px; padding: 8px 14px; font-weight: 700; cursor: pointer; font-size: 13px; display: inline-flex; align-items: center; gap: 6px;
}
.add-folder-btn, .refresh-btn, .btn-primary { background: #0f3d24; color: #fff; }
.ghost-btn { background: #eef8ea; color: #0f7a3a; }
.retry-btn { background: #fff0dc; color: #8a4b00; font-size: 12px; padding: 5px 10px; }
.btn-secondary { background: #e1e8e3; color: #243b2c; }
.btn-danger { background: #a71d24; color: #fff; }
.add-folder-btn:disabled, .refresh-btn:disabled, .ghost-btn:disabled, .retry-btn:disabled, .btn-primary:disabled { opacity: .55; cursor: not-allowed; }
.add-folder-btn:focus-visible, .refresh-btn:focus-visible, .ghost-btn:focus-visible, .retry-btn:focus-visible,
.logout-btn:focus-visible, .folder-select-btn:focus-visible, .delete-folder-btn:focus-visible,
.paper-title-btn:focus-visible, .delete-btn:focus-visible, .upload-section:focus-visible,
.close-modal-btn:focus-visible, .btn-primary:focus-visible, .btn-secondary:focus-visible, .btn-danger:focus-visible {
  outline: 3px solid rgba(162,242,109,.75); outline-offset: 2px;
}

.folder-list { list-style: none; padding: 0; margin: 12px 0 0; }
.folder-item { display: flex; justify-content: space-between; align-items: center; gap: 6px; padding: 4px; border-radius: 8px; }
.folder-item:hover, .folder-item.active { background: #edf8ec; }
.folder-select-btn { flex: 1; border: 0; background: transparent; color: #1a3322; display: flex; align-items: center; justify-content: space-between; text-align: left; cursor: pointer; font-weight: 700; padding: 6px 8px; border-radius: 6px; gap: 8px; }
.folder-label { display: flex; align-items: center; gap: 6px; }
.folder-count { font-size: 12px; color: #66806e; background: #f0f4f1; padding: 2px 7px; border-radius: 99px; }
.delete-folder-btn { background: transparent; border: 0; cursor: pointer; padding: 6px; border-radius: 6px; color: #8a9a90; display: flex; align-items: center; }
.delete-folder-btn:hover { color: #a71d24; background: #fff0f0; }

.upload-section { cursor: pointer; outline: none; min-height: 180px; }
.upload-box { border: 2px dashed #cfe0d3; border-radius: 14px; padding: 36px 24px; text-align: center; cursor: pointer; transition: border-color .2s, background .2s; height: 100%; box-sizing: border-box; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; }
.upload-section.dragging .upload-box, .upload-section:focus-visible .upload-box { border-color: #0f7a3a; background: #f2fbef; }
.upload-section.busy .upload-box { cursor: wait; }
.upload-icon-wrap { color: #0f7a3a; opacity: 0.7; }
.upload-section.dragging .upload-icon-wrap { opacity: 1; }
.upload-box p { margin: 0; color: #0f3d24; font-weight: 700; font-size: 14px; }
.upload-sub { font-size: 12px; color: #66806e; }
.spin { animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

.error-banner, .section-error {
  display: flex; justify-content: space-between; gap: 12px; align-items: center;
  background: #fff5f5; color: #9b1c1c; border: 1px solid #ffd6d6; border-radius: 12px; padding: 12px 14px;
}
.error-banner button { border: 0; border-radius: 8px; background: #9b1c1c; color: #fff; font-weight: 700; padding: 7px 10px; cursor: pointer; }

/* Batch section */
.batch-section { border-left: 3px solid #1f62b0; }
.batch-section.batch-done { border-left-color: #0f7a3a; }
.batch-header { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 16px; }
.batch-header h3 { margin: 0 0 4px; font-size: 14px; color: #0f3d24; display: flex; align-items: center; gap: 8px; }
.batch-header p { margin: 0; color: #667e6e; font-size: 12px; }
.batch-header-actions { display: flex; gap: 8px; flex-shrink: 0; }
.batch-status-icon { display: inline-flex; align-items: center; }
.batch-status-icon.success { color: #0f7a3a; }
.batch-status-icon.active-pulse { width: 9px; height: 9px; border-radius: 50%; background: #1f62b0; box-shadow: 0 0 0 0 rgba(31,98,176,.4); animation: pulse-dot 1.5s ease-in-out infinite; }
@keyframes pulse-dot { 0%, 100% { box-shadow: 0 0 0 0 rgba(31,98,176,.4); } 50% { box-shadow: 0 0 0 6px rgba(31,98,176,0); } }

.batch-progress-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 12px; margin-bottom: 18px; }
.batch-progress-card { border: 1px solid #edf2ee; border-radius: 10px; padding: 12px; }
.batch-progress-card > span { display: block; color: #667e6e; font-size: 12px; }
.batch-progress-card > strong { display: block; margin: 6px 0 8px; font-size: 20px; color: #0f3d24; }
.batch-progress-card small { color: #667e6e; font-size: 11px; }
.batch-task-list { display: flex; flex-direction: column; gap: 10px; }
.batch-task-card { border: 1px solid #edf2ee; border-radius: 10px; padding: 12px; }
.batch-task-card.failed { border-color: #ffd6d6; background: #fff8f8; }
.batch-task-card.done, .batch-task-card.completed { background: #f8fbf8; }
.task-name { font-weight: 700; color: #1a3322; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 340px; }
.task-meta { flex-wrap: nowrap; align-items: center; }
.task-meta-right { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
.elapsed-label { font-size: 11px; color: #66806e; font-variant-numeric: tabular-nums; }
.task-foot { color: #667e6e; font-size: 12px; flex-wrap: wrap; margin-top: 4px; }
.task-error { color: #a71d24; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 200px; }

.progress-bar-wrapper { height: 8px; background: #edf2ee; border-radius: 999px; overflow: hidden; margin: 10px 0 0; }
.progress-bar-fill { height: 100%; background: linear-gradient(90deg, #0f7a3a, #a2f26d); transition: width .3s ease; }
.progress-bar-fill.ingest { background: linear-gradient(90deg, #1f62b0, #73b3ff); }

/* Search */
.search-box { position: relative; display: flex; align-items: center; }
.search-icon { position: absolute; left: 10px; color: #8a9a90; pointer-events: none; }
.search-box input { padding: 9px 12px 9px 30px; border: 1px solid #d8e4dc; border-radius: 10px; font-size: 13px; width: 260px; outline: none; }
.search-box input:focus { border-color: #0f7a3a; }

/* Papers table */
.table-container { overflow: auto; margin-top: 14px; }
table { width: 100%; border-collapse: collapse; min-width: 720px; }
th, td { padding: 11px 12px; border-bottom: 1px solid #edf2ee; text-align: left; font-size: 13px; }
th { color: #667e6e; font-size: 12px; }
.paper-title-btn { border: 0; background: transparent; color: #0f7a3a; font-weight: 700; cursor: pointer; text-align: left; padding: 0; font-size: 13px; }
.paper-title-btn:hover { text-decoration: underline; }
.status-badge { padding: 3px 9px; border-radius: 999px; background: #eef8ea; color: #0f7a3a; font-size: 11px; font-weight: 700; white-space: nowrap; }
.status-badge.queued, .status-badge.pending { background: #fff7dd; color: #8a5a00; }
.status-badge.parsing, .status-badge.indexing, .status-badge.running, .status-badge.processing { background: #eaf3ff; color: #1f5f9f; }
.status-badge.done, .status-badge.completed { background: #eef8ea; color: #0f7a3a; }
.status-badge.failed, .status-badge.error { background: #fff0f0; color: #a71d24; }
.delete-btn { color: #8a9a90; background: transparent; border: 0; cursor: pointer; padding: 4px; border-radius: 4px; display: flex; align-items: center; }
.delete-btn:hover { color: #a71d24; background: #fff0f0; }
.empty-row, .empty-list-item { text-align: center; color: #667e6e; padding: 24px; }

/* Modals */
.modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,.3); display: flex; justify-content: center; align-items: center; z-index: 100; }
.modal-card { background: #fff; border-radius: 16px; padding: 28px; min-width: 360px; max-width: 92vw; box-shadow: 0 12px 40px rgba(0,0,0,.15); }
.modal-header { display: flex; justify-content: space-between; align-items: center; }
.modal-header h3 { margin: 0; color: #0f3d24; }
.modal-body { margin: 16px 0; }
.modal-footer { display: flex; gap: 12px; justify-content: flex-end; }
.close-modal-btn { background: transparent; border: 0; cursor: pointer; font-size: 20px; color: #667e6e; padding: 4px; }
.form-group label { display: block; margin-bottom: 8px; color: #667e6e; font-size: 13px; font-weight: 700; }
.form-group input { width: 100%; box-sizing: border-box; padding: 12px; border: 1px solid #e1e8e3; border-radius: 10px; font-size: 14px; outline: none; }
.form-group input:focus { border-color: #0f7a3a; }

@media (max-width: 900px) {
  .app-layout { flex-direction: column; }
  .main-content { height: auto; min-height: calc(100vh - 60px); }
  .content-header { padding: 18px 20px; align-items: flex-start; flex-direction: column; }
  .content-body { padding: 20px; }
  .control-panel { flex-direction: column; }
  .section-title, .table-header { flex-direction: column; align-items: stretch; }
  .search-box input, .refresh-btn, .ghost-btn { width: 100%; box-sizing: border-box; }
  .task-meta { flex-wrap: wrap; }
  .task-name { max-width: 100%; }
}
@media (max-width: 520px) {
  .content-body { padding: 16px; }
  .folders-section, .papers-section, .batch-section { padding: 16px; }
  .upload-box { padding: 28px 16px; }
  .modal-card { min-width: 0; width: calc(100vw - 32px); padding: 22px; }
}
</style>
