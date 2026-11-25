import { request, API_BASE_URL } from './apiClient';
import {
  PageItem,
  PageDetail,
  PageReorderItem,
  ReorderPagesRequest,
} from '@/types';

export const pagesApi = {
  listByChapter: async (chapterId: string): Promise<PageItem[]> => {
    return request<PageItem[]>(`/chapters/${chapterId}/pages`);
  },

  get: async (id: string): Promise<PageDetail> => {
    return request<PageDetail>(`/pages/${id}`);
  },

  delete: async (id: string): Promise<void> => {
    return request<void>(`/pages/${id}`, {
      method: 'DELETE',
    });
  },

  reorder: async (
    chapterId: string,
    orders: PageReorderItem[]
  ): Promise<PageItem[]> => {
    const payload: ReorderPagesRequest = { orders };
    return request<PageItem[]>(`/chapters/${chapterId}/pages/reorder`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  getImageUrl: (pageId: string): string => {
    return `${API_BASE_URL}/pages/${pageId}/image`;
  },

  getThumbnailUrl: (pageId: string): string => {
    return `${API_BASE_URL}/pages/${pageId}/thumbnail`;
  },
};

