import { request } from './apiClient';
import { Job, JobCancelResponse, HealthResponse } from '@/types';

export const jobsApi = {
  get: async (id: string): Promise<Job> => {
    return request<Job>(`/jobs/${id}`);
  },

  cancel: async (id: string): Promise<JobCancelResponse> => {
    return request<JobCancelResponse>(`/jobs/${id}/cancel`, {
      method: 'POST',
    });
  },

  health: async (): Promise<HealthResponse> => {
    return request<HealthResponse>('/health');
  },
};

