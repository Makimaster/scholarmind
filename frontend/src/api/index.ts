import api, { API_BASE_URL, apiUrl, authHeaders } from './request';
import type { AxiosProgressEvent } from 'axios';

export interface LoginPayload { username: string; password: string }
export interface RegisterPayload { username: string; email: string; password: string }
export interface User { id: number; username: string; email: string; role: string; is_active?: boolean }
export interface TokenResponse { access_token: string; token_type: string }

export interface Paper {
  id: string;
  title: string;
  authors: string[] | string | null;
  journal?: string | null;
  year?: number | null;
  abstract?: string | null;
  folder_id?: string | null;
  status: string;
  file_key: string;
  file_size: number;
  pages: number;
  created_at: string;
  updated_at?: string | null;
  batch_id?: string | null;
}

export interface Folder {
  id: string;
  name: string;
  parent_id?: string | null;
  paper_count: number;
  created_at: string;
}

export interface PaperUploadResponse {
  batch_id: string;
  tasks: string[];
}

export interface IngestBatchProgress {
  batch_id: string;
  status: string;
  total_tasks: number;
  completed_tasks: number;
  failed_tasks: number;
  created_at: string;
}

export interface TaskRetryResponse {
  task_id: string;
  status: string;
  message: string;
}

export interface Citation {
  paper_id: number;
  paper_title: string;
  page: number;
  page_num: number;
  chunk_id: string;
  bbox: string;
  chunk_type: 'text' | 'table' | 'figure' | 'formula' | string;
  content: string;
  image_key?: string | null;
}

export interface ChatQueryPayload {
  conversation_id: number;
  question: string;
  scope_type?: 'all' | 'folder' | 'papers';
  folder_id?: string | null;
  paper_ids?: string[] | null;
}

export interface IngestionTask {
  id: string;
  paper_id?: string | null;
  title: string;
  file_name?: string;
  status: string;
  stage?: string;
  progress: number;
  error?: string | null;
  error_msg?: string | null;
  started_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface QueryLog {
  id: string;
  user_id?: number;
  question: string;
  rewritten_query?: string | null;
  latency_ms: number;
  prompt_tokens: number;
  completion_tokens: number;
  retrieved_chunk_ids?: string[];
  feedback?: number | null;
  created_at: string;
}

export interface SystemStats {
  paper_count: number;
  chunk_count: number;
  total_queries: number;
  average_latency_ms: number;
}

export const authApi = {
  async login(payload: LoginPayload) {
    const { data } = await api.post<TokenResponse>('/auth/login', payload);
    return data;
  },
  async register(payload: RegisterPayload) {
    const { data } = await api.post<User>('/auth/register', payload);
    return data;
  },
  async me() {
    const { data } = await api.get<User>('/auth/me');
    return data;
  },
};

export const chatApi = {
  queryUrl() { return apiUrl('/chat/query'); },
  headers: authHeaders,
  async createConversation(payload: { title?: string; folder_id?: number | null; paper_ids?: number[] }) {
    const { data } = await api.post('/chat/conversations', payload);
    return data;
  },
  async listConversations() {
    const { data } = await api.get('/chat/conversations');
    return data;
  },
  async listMessages(conversationId: number) {
    const { data } = await api.get(`/chat/conversations/${conversationId}/messages`);
    return data;
  },
};

export const paperApi = {
  async upload(files: File[], folderId?: number | null, onUploadProgress?: (event: AxiosProgressEvent) => void) {
    const formData = new FormData();
    files.forEach((file) => formData.append('files', file));
    if (folderId !== undefined && folderId !== null) formData.append('folder_id', String(folderId));
    const { data } = await api.post<PaperUploadResponse>('/papers/upload', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      onUploadProgress,
    });
    return data;
  },
  async list(params?: { folder_id?: string; status?: string }) {
    const { data } = await api.get<Paper[]>('/papers', { params });
    return data;
  },
  async delete(id: string) {
    const { data } = await api.delete(`/papers/${id}`);
    return data;
  },
  async reparse(id: string) {
    const { data } = await api.post<{ status: string; message: string; task_id: string }>(`/papers/${id}/reparse`);
    return data;
  },
  async figureUrl(imageKey: string) {
    const { data } = await api.get<{ url: string }>('/papers/figures/url', { params: { image_key: imageKey } });
    return data.url;
  },
  async progress(batchId: string) {
    return ingestApi.batch(batchId);
  },
};

export const ingestApi = {
  async batch(batchId: string) {
    const { data } = await api.get<IngestBatchProgress>(`/ingest/batches/${batchId}`);
    return data;
  },
  async tasks(params?: { batch_id?: string }) {
    const { data } = await api.get<IngestionTask[]>('/ingest/tasks', { params });
    return data;
  },
  async retryTask(id: string) {
    const { data } = await api.post<TaskRetryResponse>(`/ingest/tasks/${id}/retry`);
    return data;
  },
};

export const foldersApi = {
  async list() {
    const { data } = await api.get<Folder[]>('/folders');
    return data;
  },
  async create(payload: { name: string; parent_id?: number | null }) {
    const { data } = await api.post<Folder>('/folders', payload);
    return data;
  },
  async delete(id: string) {
    const { data } = await api.delete(`/folders/${id}`);
    return data;
  },
};

export const settingsApi = {
  async get() {
    const { data } = await api.get<{ settings: Record<string, boolean> }>('/settings');
    return data;
  },
  async save(payload: Record<string, boolean>) {
    const { data } = await api.put('/settings', payload);
    return data;
  },
};

export const reviewApi = {
  generateUrl() { return apiUrl('/review/generate'); },
  headers: authHeaders,
};

export const observabilityApi = {
  async ingestion() {
    const { data } = await api.get<IngestionTask[]>('/observability/ingestion');
    return data;
  },
  async logs() {
    const { data } = await api.get<QueryLog[]>('/observability/query-logs');
    return data;
  },
  async stats() {
    const { data } = await api.get<SystemStats>('/stats/overview');
    return data;
  },
};

export { api, API_BASE_URL, apiUrl, authHeaders };
export default api;
