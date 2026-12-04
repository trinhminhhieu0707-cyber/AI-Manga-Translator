import { request, API_BASE_URL } from './apiClient';
import {
  InpaintChapterJobRequest,
  InpaintJobRequest,
  InpaintRestoreRequest,
  Job,
  PageInpaintInfo,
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

  inpaintPage: async (
    pageId: string,
    data: InpaintJobRequest = {}
  ): Promise<Job> => {
    return request<Job>(`/pages/${pageId}/inpaint`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  inpaintChapter: async (
    chapterId: string,
    data: InpaintChapterJobRequest = {}
  ): Promise<Job> => {
    return request<Job>(`/chapters/${chapterId}/inpaint`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  getInpaintInfo: async (pageId: string): Promise<PageInpaintInfo> => {
    return request<PageInpaintInfo>(`/pages/${pageId}/inpaint/info`);
  },

  restoreInpaint: async (
    pageId: string,
    data: InpaintRestoreRequest = {}
  ): Promise<PageInpaintInfo> => {
    return request<PageInpaintInfo>(`/pages/${pageId}/inpaint/restore`, {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  restoreBubbleInpaint: async (
    pageId: string,
    bubbleId: string
  ): Promise<PageInpaintInfo> => {
    return request<PageInpaintInfo>(
      `/pages/${pageId}/bubbles/${bubbleId}/inpaint/restore`,
      {
        method: 'POST',
      }
    );
  },

  getImageUrl: (pageId: string): string => {
    return `${API_BASE_URL}/pages/${pageId}/image`;
  },

  getThumbnailUrl: (pageId: string): string => {
    return `${API_BASE_URL}/pages/${pageId}/thumbnail`;
  },

  getInpaintedUrl: (pageId: string, version?: number | null): string => {
    const q = version !== null && version !== undefined ? `?v=${version}` : '';
    return `${API_BASE_URL}/pages/${pageId}/inpainted${q}`;
  },

  getMaskUrl: (pageId: string, version?: number | null): string => {
    const q = version !== null && version !== undefined ? `?v=${version}` : '';
    return `${API_BASE_URL}/pages/${pageId}/mask${q}`;
  },
};

