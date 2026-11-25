import { ApiErrorDetail, ApiErrorResponse } from '@/types';

export class ApiError extends Error {
  code: string;
  status: number;
  details?: unknown;

  constructor(status: number, error: ApiErrorDetail) {
    super(error.message);
    this.name = 'ApiError';
    this.status = status;
    this.code = error.code;
    this.details = error.details;
  }
}

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000/api/v1';

export async function request<T>(
  endpoint: string,
  options: RequestInit = {}
): Promise<T> {
  const url = `${API_BASE_URL}${endpoint.startsWith('/') ? endpoint : `/${endpoint}`}`;

  const defaultHeaders: Record<string, string> = {};
  if (!(options.body instanceof FormData)) {
    defaultHeaders['Content-Type'] = 'application/json';
  }

  const mergedOptions: RequestInit = {
    ...options,
    headers: {
      ...defaultHeaders,
      ...options.headers,
    },
  };

  let response: Response;
  try {
    response = await fetch(url, mergedOptions);
  } catch (error) {
    // Network error / connection refused
    throw new ApiError(0, {
      code: 'NETWORK_ERROR',
      message:
        'Không thể kết nối đến máy chủ backend (127.0.0.1:8000). Vui lòng kiểm tra backend đã được khởi động chưa.',
      details: error,
    });
  }

  if (response.status === 204) {
    return null as T;
  }

  let data: unknown;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    const errorData = data as ApiErrorResponse | null;
    const detail: ApiErrorDetail = errorData?.error || {
      code: `HTTP_${response.status}`,
      message: response.statusText || 'Yêu cầu thất bại.',
    };
    throw new ApiError(response.status, detail);
  }

  return data as T;
}

