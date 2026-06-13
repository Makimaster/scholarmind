import { defineStore } from 'pinia';
import { computed, reactive, ref } from 'vue';
import { ingestApi, observabilityApi, type IngestionTask, type QueryLog, type SystemStats } from '../api';

type RefreshOptions = { silent?: boolean };
type SectionKey = 'ingestion' | 'queryLogs' | 'stats';

const ACTIVE_STAGES = new Set(['pending', 'queued', 'parsing', 'indexing', 'running', 'processing']);
const FAILED_STAGES = new Set(['failed', 'error']);

function taskState(task: IngestionTask): string {
  return String(task.stage || task.status || '').toLowerCase();
}

function isActiveTask(task: IngestionTask): boolean {
  return ACTIVE_STAGES.has(taskState(task));
}

function isFailedTask(task: IngestionTask): boolean {
  return FAILED_STAGES.has(taskState(task)) || FAILED_STAGES.has(String(task.status || '').toLowerCase());
}

function errorMessage(error: unknown): string {
  if (typeof error === 'object' && error !== null && 'response' in error) {
    const response = (error as { response?: { data?: { detail?: string; message?: string } } }).response;
    return response?.data?.detail || response?.data?.message || '请求失败，请稍后重试。';
  }
  if (error instanceof Error) return error.message;
  return '请求失败，请稍后重试。';
}

export const useObservabilityStore = defineStore('observability', () => {
  const ingestionTasks = ref<IngestionTask[]>([]);
  const queryLogs = ref<QueryLog[]>([]);
  const stats = ref<SystemStats | null>(null);

  const loading = reactive<Record<SectionKey, boolean>>({
    ingestion: false,
    queryLogs: false,
    stats: false,
  });
  const errors = reactive<Record<SectionKey, string | null>>({
    ingestion: null,
    queryLogs: null,
    stats: null,
  });
  const lastUpdated = reactive<Record<SectionKey, string | null>>({
    ingestion: null,
    queryLogs: null,
    stats: null,
  });
  const inFlight = reactive<Record<SectionKey, boolean>>({
    ingestion: false,
    queryLogs: false,
    stats: false,
  });

  const retryingTaskId = ref<string | null>(null);
  const pollTimer = ref<number | null>(null);
  const pollIntervalMs = ref(5000);
  const pollingEnabled = ref(false);

  const totalQueries = computed(() => stats.value?.total_queries ?? queryLogs.value.length);
  const averageLatency = computed(() => stats.value?.average_latency_ms ?? 0);
  const paperCount = computed(() => stats.value?.paper_count ?? 0);
  const chunkCount = computed(() => stats.value?.chunk_count ?? 0);
  const activeTasks = computed(() => ingestionTasks.value.filter(isActiveTask));
  const failedTasks = computed(() => ingestionTasks.value.filter(isFailedTask));
  const hasActiveTasks = computed(() => activeTasks.value.length > 0);
  const isAnyLoading = computed(() => loading.ingestion || loading.queryLogs || loading.stats);
  const loadingLegacy = computed(() => isAnyLoading.value);
  const successRate = computed(() => {
    if (!ingestionTasks.value.length) return 100;
    return Math.round(((ingestionTasks.value.length - failedTasks.value.length) / ingestionTasks.value.length) * 100);
  });
  const pipelineSummary = computed(() => {
    const total = ingestionTasks.value.length;
    const failed = failedTasks.value.length;
    const active = activeTasks.value.length;
    const averageProgress = total
      ? Math.round(ingestionTasks.value.reduce((sum, task) => sum + Number(task.progress || 0), 0) / total)
      : 0;
    return { total, failed, active, averageProgress };
  });
  const latestUpdatedAt = computed(() => {
    const values = Object.values(lastUpdated).filter(Boolean) as string[];
    if (!values.length) return null;
    return values.sort().at(-1) || null;
  });

  function stamp(section: SectionKey) {
    lastUpdated[section] = new Date().toISOString();
  }

  async function refreshIngestion(options: RefreshOptions = {}) {
    const silent = options.silent ?? false;
    if (silent && inFlight.ingestion) return;
    inFlight.ingestion = true;
    if (!silent) loading.ingestion = true;
    try {
      ingestionTasks.value = await observabilityApi.ingestion();
      errors.ingestion = null;
      stamp('ingestion');
    } catch (error) {
      errors.ingestion = errorMessage(error);
    } finally {
      inFlight.ingestion = false;
      loading.ingestion = false;
    }
  }

  async function refreshQueryLogs(options: RefreshOptions = {}) {
    const silent = options.silent ?? false;
    if (silent && inFlight.queryLogs) return;
    inFlight.queryLogs = true;
    if (!silent) loading.queryLogs = true;
    try {
      queryLogs.value = await observabilityApi.logs();
      errors.queryLogs = null;
      stamp('queryLogs');
    } catch (error) {
      errors.queryLogs = errorMessage(error);
    } finally {
      inFlight.queryLogs = false;
      loading.queryLogs = false;
    }
  }

  async function refreshStats(options: RefreshOptions = {}) {
    const silent = options.silent ?? false;
    if (silent && inFlight.stats) return;
    inFlight.stats = true;
    if (!silent) loading.stats = true;
    try {
      stats.value = await observabilityApi.stats();
      errors.stats = null;
      stamp('stats');
    } catch (error) {
      errors.stats = errorMessage(error);
    } finally {
      inFlight.stats = false;
      loading.stats = false;
    }
  }

  async function refreshAll(options: RefreshOptions = {}) {
    const silent = options.silent ?? false;
    if (!silent) restartPollingDelay();
    await Promise.all([
      refreshIngestion({ silent }),
      refreshQueryLogs({ silent }),
      refreshStats({ silent }),
    ]);
    if (!silent) restartPollingDelay();
  }

  async function retryTask(taskId: string) {
    retryingTaskId.value = taskId;
    try {
      await ingestApi.retryTask(taskId);
      errors.ingestion = null;
      await refreshIngestion({ silent: true });
      restartPollingDelay();
    } catch (error) {
      errors.ingestion = errorMessage(error);
    } finally {
      retryingTaskId.value = null;
    }
  }

  function tick() {
    if (!pollingEnabled.value) return;
    if (document.visibilityState === 'hidden') {
      stopPolling();
      return;
    }
    void refreshAll({ silent: true });
  }

  function startPolling(intervalMs = pollIntervalMs.value) {
    pollIntervalMs.value = intervalMs;
    pollingEnabled.value = true;
    if (pollTimer.value !== null) window.clearInterval(pollTimer.value);
    pollTimer.value = window.setInterval(tick, pollIntervalMs.value);
  }

  function stopPolling() {
    pollingEnabled.value = false;
    if (pollTimer.value !== null) {
      window.clearInterval(pollTimer.value);
      pollTimer.value = null;
    }
  }

  function restartPollingDelay() {
    if (!pollingEnabled.value) return;
    startPolling(pollIntervalMs.value);
  }

  async function handleVisibilityChange() {
    if (document.visibilityState === 'hidden') {
      stopPolling();
      return;
    }
    await refreshAll({ silent: false });
    startPolling(pollIntervalMs.value);
  }

  return {
    ingestionTasks,
    queryLogs,
    stats,
    loading,
    errors,
    lastUpdated,
    inFlight,
    retryingTaskId,
    pollingEnabled,
    totalQueries,
    averageLatency,
    successRate,
    paperCount,
    chunkCount,
    activeTasks,
    failedTasks,
    hasActiveTasks,
    isAnyLoading,
    loadingLegacy,
    pipelineSummary,
    latestUpdatedAt,
    refreshIngestion,
    refreshQueryLogs,
    refreshStats,
    refreshAll,
    retryTask,
    startPolling,
    stopPolling,
    restartPollingDelay,
    handleVisibilityChange,
  };
});
