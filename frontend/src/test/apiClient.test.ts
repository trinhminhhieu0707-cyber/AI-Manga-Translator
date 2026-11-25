import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { request, ApiError } from '@/services/apiClient';

describe('apiClient request', () => {
  const originalFetch = global.fetch;

  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    global.fetch = originalFetch;
  });

  it('returns parsed json on 200 OK', async () => {
    const mockData = { id: 'proj-1', title: 'One Piece' };
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => mockData,
    });

    const res = await request('/projects');
    expect(res).toEqual(mockData);
  });

  it('returns null on 204 No Content', async () => {
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 204,
      json: async () => null,
    });

    const res = await request('/projects/123', { method: 'DELETE' });
    expect(res).toBeNull();
  });

  it('throws ApiError with server details on 404/422 response', async () => {
    const errorPayload = {
      error: {
        code: 'NOT_FOUND',
        message: "Project 'abc' not found.",
      },
    };

    global.fetch = vi.fn().mockResolvedValue({
      ok: false,
      status: 404,
      json: async () => errorPayload,
    });

    await expect(request('/projects/abc')).rejects.toThrow(ApiError);
    try {
      await request('/projects/abc');
    } catch (err) {
      const apiErr = err as ApiError;
      expect(apiErr.status).toBe(404);
      expect(apiErr.code).toBe('NOT_FOUND');
      expect(apiErr.message).toBe("Project 'abc' not found.");
    }
  });

  it('throws ApiError with friendly message on network disconnect', async () => {
    global.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));

    await expect(request('/health')).rejects.toThrow(ApiError);
    try {
      await request('/health');
    } catch (err) {
      const apiErr = err as ApiError;
      expect(apiErr.status).toBe(0);
      expect(apiErr.code).toBe('NETWORK_ERROR');
      expect(apiErr.message).toContain('Không thể kết nối');
    }
  });
});

