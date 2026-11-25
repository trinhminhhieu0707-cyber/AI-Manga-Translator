import { request } from './apiClient';
import {
  Project,
  ProjectDetail,
  ProjectCreateInput,
  ProjectUpdateInput,
} from '@/types';

export const projectsApi = {
  list: async (): Promise<Project[]> => {
    return request<Project[]>('/projects');
  },

  get: async (id: string): Promise<ProjectDetail> => {
    return request<ProjectDetail>(`/projects/${id}`);
  },

  create: async (data: ProjectCreateInput): Promise<Project> => {
    return request<Project>('/projects', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  update: async (id: string, data: ProjectUpdateInput): Promise<Project> => {
    return request<Project>(`/projects/${id}`, {
      method: 'PATCH',
      body: JSON.stringify(data),
    });
  },

  delete: async (id: string): Promise<void> => {
    return request<void>(`/projects/${id}`, {
      method: 'DELETE',
    });
  },
};

