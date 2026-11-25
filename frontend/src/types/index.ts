export type ReadingDirection = 'rtl' | 'ltr';

export type JobStatus = 'pending' | 'running' | 'completed' | 'failed' | 'cancelled';

export interface ApiErrorDetail {
  code: string;
  message: string;
  details?: unknown;
}

export interface ApiErrorResponse {
  error: ApiErrorDetail;
}

export interface HealthResponse {
  status: string;
  version: string;
  database: string;
  storage: string;
  worker_online: boolean;
  active_workers: number;
}

// Project
export interface Project {
  id: string;
  title: string;
  description: string | null;
  source_language: string;
  target_language: string;
  reading_direction: ReadingDirection;
  translation_style: string;
  character_notes: string | null;
  status: string;
  created_at: string;
  updated_at: string;
}

export interface ProjectDetail extends Project {
  chapter_count: number;
}

export interface ProjectCreateInput {
  title: string;
  description?: string | null;
  source_language?: string;
  target_language?: string;
  reading_direction?: ReadingDirection;
  translation_style?: string;
  character_notes?: string | null;
}

export interface ProjectUpdateInput {
  title?: string;
  description?: string | null;
  source_language?: string;
  target_language?: string;
  reading_direction?: ReadingDirection;
  translation_style?: string;
  character_notes?: string | null;
  status?: string;
}

// Chapter
export interface Chapter {
  id: string;
  project_id: string;
  title: string;
  chapter_number: number;
  summary: string | null;
  status: string;
  created_at: string;
}

export interface ChapterDetail extends Chapter {
  page_count: number;
}

export interface ChapterCreateInput {
  title: string;
  chapter_number: number;
  summary?: string | null;
}

export interface ChapterUpdateInput {
  title?: string;
  summary?: string | null;
  status?: string;
}

// Page & Asset
export interface Asset {
  id: string;
  page_id: string;
  asset_type: 'thumbnail' | 'mask' | 'preprocessed' | 'inpainted' | 'export';
  file_path: string;
  mime_type: string;
  checksum: string;
  version: number;
  created_at: string;
}

export interface PageItem {
  id: string;
  chapter_id: string;
  page_number: number;
  original_filename: string;
  width: number;
  height: number;
  file_size: number;
  checksum: string;
  detected_source_language: string | null;
  status: string;
  created_at: string;
  thumbnail_url: string | null;
  image_url: string | null;
}

export interface PageDetail extends PageItem {
  assets: Asset[];
}

export interface PageReorderItem {
  page_id: string;
  page_number: number;
}

export interface ReorderPagesRequest {
  orders: PageReorderItem[];
}

export interface UploadRejectedItem {
  filename: string;
  reason: string;
  error_code: string;
}

export interface UploadBatchResponse {
  accepted: PageItem[];
  rejected: UploadRejectedItem[];
  total_accepted: number;
  total_rejected: number;
}

// Job
export interface Job {
  id: string;
  chapter_id: string | null;
  page_id: string | null;
  parent_job_id: string | null;
  job_type: string;
  status: JobStatus;
  current_stage: string | null;
  progress: number;
  error_message: string | null;
  retry_count: number;
  created_at: string;
  updated_at: string;
  is_simulation: boolean;
}

export interface JobCancelResponse {
  id: string;
  status: string;
  message: string;
}

export interface DemoJobCreateInput {
  delay_per_stage_seconds?: number;
}

export interface WebSocketJobProgressMessage {
  job_id: string;
  chapter_id: string | null;
  page_id: string | null;
  job_type: string;
  status: JobStatus;
  current_stage: string | null;
  progress: number;
  is_simulation: boolean;
  notice: string;
}

