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
  low_resolution?: boolean;
  low_resolution_warning?: string | null;
  bubble_count?: number;
  needs_review_count?: number;
  ignored_count?: number;
  active_job_id?: string | null;
  active_job_status?: string | null;
  active_job_stage?: string | null;
  active_job_progress?: number | null;
  last_error?: string | null;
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

// ==========================================
// Bubble & OCR Types (M2a / M2b)
// ==========================================

export type BubbleType = 'speech' | 'sfx' | 'narration' | 'unknown';
export type Orientation = 'vertical' | 'horizontal' | 'unknown';

export interface OCRResult {
  id: string;
  bubble_id: string;
  provider: string;
  provider_version: string;
  source_text: string;
  detected_language: string | null;
  confidence: number;
  orientation: string;
  is_manual_edit: boolean;
  is_current: boolean;
  status: string;
  created_at: string;
}

export interface BubbleGeometry {
  bbox: [number, number, number, number];
  bubble_bbox?: [number, number, number, number] | null;
  text_regions?: [number, number, number, number][];
  source_class?: string;
  orientation_hint?: string;
  manual_no_bubble?: boolean;
  panel_bbox?: [number, number, number, number];
  panel_order?: number;
  panel_split_confidence?: string;
  [key: string]: unknown;
}

export interface Bubble {
  id: string;
  page_id: string;
  panel_id: string | null;
  bubble_type: BubbleType;
  geometry: BubbleGeometry;
  mask_path: string | null;
  reading_order: number;
  speaker_id: string | null;
  confidence: number;
  status: string;
  is_manual: boolean;
  order_locked: boolean;
  is_ignored: boolean;
  low_confidence: boolean;
  needs_review: boolean;
  is_punctuation_only?: boolean;
  review_reasons: string[];
  suggested_type?: 'speech' | 'narration' | null;
  suggestion_label?: string | null;
  suggestion_dismissed?: boolean;
  ocr_invalidated: boolean;
  current_ocr: OCRResult | null;
  ocr_history_count: number;
  ocr_history?: OCRResult[];
  created_at: string;
  updated_at: string;
}

export interface PanelRegion {
  panel_id: string;
  order: number;
  bbox: [number, number, number, number];
}

export interface PageBubblesResponse {
  page_id: string;
  project_source_language?: string | null;
  detected_source_language: string | null;
  language_mismatch_warning?: string | null;
  low_ocr_confidence_threshold: number;
  low_detection_score_threshold: number;
  low_resolution: boolean;
  low_resolution_warning: string | null;
  panel_split_used: boolean;
  panel_split_fallback: boolean;
  panel_split_reason: string | null;
  panel_split_confidence: string | null;
  panels: PanelRegion[];
  warnings: string[];
  total_count: number;
  needs_review_count: number;
  punctuation_only_count?: number;
  ignored_count: number;
  suggested_count?: number;
  bubbles: Bubble[];
}

export interface BubbleCreateInput {
  geometry: { bbox: [number, number, number, number]; [key: string]: unknown };
  bubble_type?: BubbleType;
  reading_order?: number;
  run_ocr?: boolean;
  source_text?: string;
  is_ignored?: boolean;
}

export interface BubbleUpdateInput {
  geometry?: { bbox: [number, number, number, number]; [key: string]: unknown };
  bubble_type?: BubbleType;
  reading_order?: number;
  order_locked?: boolean;
  is_ignored?: boolean;
  status?: string;
}

export interface BubbleOCRUpdateInput {
  source_text: string;
  detected_language?: string;
  orientation?: Orientation;
}

export interface BubbleReorderItem {
  bubble_id: string;
  reading_order: number;
}

export interface BubbleReorderRequest {
  orders: BubbleReorderItem[];
}

export interface BubbleBatchIgnoreRequest {
  bubble_ids: string[];
  is_ignored: boolean;
}

export interface BubbleBatchTypeRequest {
  bubble_ids: string[];
  bubble_type: BubbleType;
}

export interface BubbleBatchReviewRequest {
  bubble_ids: string[];
  reviewed: boolean;
}

export interface BubbleSuggestionActionRequest {
  action: 'accept' | 'dismiss';
  bubble_ids?: string[];
  bubble_type?: 'speech' | 'narration';
}

export interface PageAttachBubblesResponse {
  page_id: string;
  attached_count: number;
  unmatched_count: number;
  skipped_count: number;
  attached_bubble_ids: string[];
  bubbles: Bubble[];
}

// ==========================================
// Inpainting Types (M3a / M3b)
// ==========================================

export type InpaintMethod = 'auto' | 'solid_fill' | 'opencv_telea' | 'opencv_ns' | 'lama';
export type InpaintViewMode = 'original' | 'inpainted' | 'split';

export interface InpaintJobRequest {
  bubble_ids?: string[] | null;
  include_types?: BubbleType[];
  dilate_px?: number;
  method?: InpaintMethod;
  provider?: string;
  force?: boolean;
  allow_high_risk?: boolean;
}

export interface InpaintChapterJobRequest {
  include_types?: BubbleType[];
  dilate_px?: number;
  method?: InpaintMethod;
  provider?: string;
  force?: boolean;
  allow_high_risk?: boolean;
}

export interface InpaintRestoreRequest {
  purge_files?: boolean;
}

export interface BubbleInpaintResult {
  bubble_id: string;
  bubble_type: string;
  region_class: string;
  method_used: string;
  quality_flag: string;
  reason: string | null;
  ring_std: number;
  ring_mad: number;
  raw_ring_std?: number;
  raw_dominant_ratio?: number;
  ring_trimmed_ratio?: number;
  ellipse_applied?: boolean;
  mask_bbox_ratio?: number;
  border_preserved_ratio?: number | null;
  panel_preserved_ratio?: number | null;
  residual_dark_px?: number | null;
  residual_roi_px?: number | null;
  residual_text_ratio?: number | null;
  interior_method?: string;
  skipped_for_risk?: boolean;
  reverted_due_to_risk?: boolean;
  risk_reasons?: string[];
  undone?: boolean;
  dominant_ratio: number;
  edge_density: number;
  dilate_px: number;
  mask_pixel_count: number;
  duration_ms: number;
  inpainted: boolean;
  used_fallback_rect: boolean;
  error: string | null;
}

export interface PageInpaintInfo {
  page_id: string;
  status: 'none' | 'active' | 'invalidated' | 'restored' | string;
  invalidated: boolean;
  has_inpainted: boolean;
  has_mask: boolean;
  active_version: number | null;
  versions_kept: number;
  max_versions: number;
  inpainted_url: string | null;
  mask_url: string | null;
  inpainted_checksum: string | null;
  mask_checksum: string | null;
  provider: string | null;
  provider_version: string | null;
  method: string | null;
  dilate_px: number | null;
  include_types: string[];
  input_hash: string | null;
  total_duration_ms: number | null;
  inpainted_count: number;
  needs_review_count: number;
  ignored_skipped_ids: string[];
  excluded_type_skipped_ids: string[];
  risk_skipped_ids?: string[];
  risk_skipped_count?: number;
  undone_bubble_ids?: string[];
  warnings: string[];
  bubbles: BubbleInpaintResult[];
  updated_at: string | null;
}

export type SaveStatus = 'idle' | 'dirty' | 'saving' | 'saved' | 'error';

export interface ProviderInfo {
  provider_type: string;
  name: string;
  version: string;
  capabilities: string[];
  supported_languages: string[];
  requires_gpu: boolean;
  license: string;
  status: string;
  healthy: boolean;
  model_downloaded: boolean;
  loaded: boolean;
  message: string;
  details?: Record<string, unknown>;
}

export interface ProvidersListResponse {
  providers: ProviderInfo[];
  default_detection_provider: string;
  default_ocr_provider_ja: string;
  default_inpainting_provider?: string;
  default_source_language?: string;
  implemented_ocr_languages?: string[];
  models_root: string;
  worker_online: boolean;
  active_workers: number;
  worker_command?: string;
  download_command: string;
}

export type DetectMode = 'keep_manual' | 'reset_all';

export interface DetectJobRequest {
  mode?: DetectMode;
  force?: boolean;
  source_language?: string;
  detection_provider?: string;
  ocr_provider?: string;
  preserve_manual?: boolean;
}

