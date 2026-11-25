import { request } from './apiClient';
import {
  Chapter,
  ChapterDetail,
  ChapterCreateInput,
  ChapterUpdateInput,
  UploadBatchResponse,
  Job,
  DemoJobCreateInput,
} from '@/types';

export const chaptersApi = {
  listByProject: async (projectId: string): Promise<Chapter[]> => {
    return request<Chapter[]>(`/projects/${projectId}/chapters`);
  },

  get: async (id: string): Promise<ChapterDetail> => {
    return request<ChapterDetail>(`/chapters/${id}`);
  },

  create: async (
    projectId: string,
    data: ChapterCreateInput
  ): Promise<Chapter> => {
    return request<Chapter>(`/projects/${projectId}/chapters`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  update: async (id: string, data: ChapterUpdateInput): Promise<Chapter> => {
    return request<Chapter>(`/chapters/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  delete: async (id: string): Promise<void> => {
    return request<void>(`/chapters/${id}`, {
      method: 'DELETE',
    });
  },

  uploadPages: async (
    chapterId: string,
    files: File[]
  ): Promise<UploadBatchResponse> => {
    const formData = new FormData();
    for (const file of files) {
      formData.append('files', file);
    }

    return request<UploadBatchResponse>(`/chapters/${chapterId}/upload`, {
      method: 'POST',
      body: formData,
    });
  },

  triggerDemoJob: async (
    chapterId: string,
    input: DemoJobCreateInput = { delay_per_stage_seconds: 0.5 }
  ): Promise<Job> => {
    return request<Job>(`/chapters/${chapterId}/jobs/demo`, {
      method: 'POST',
      body: JSON.stringify(input),
    });
  },
};

