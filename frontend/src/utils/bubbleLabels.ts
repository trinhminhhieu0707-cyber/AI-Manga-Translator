import { BubbleType, InpaintMethod, ProvidersListResponse, ReadingDirection } from '@/types';
import { ApiError } from '@/services/apiClient';

export interface BubbleTypeMeta {
  value: BubbleType;
  label: string;
  shortLabel: string;
  desc: string;
}

export const BUBBLE_TYPE_OPTIONS: BubbleTypeMeta[] = [
  {
    value: 'speech',
    label: 'Thoại',
    shortLabel: 'Thoại',
    desc: 'Lời thoại trong bóng nói',
  },
  {
    value: 'narration',
    label: 'Lời dẫn',
    shortLabel: 'Dẫn',
    desc: 'Hộp dẫn chuyện hoặc lời thuyết minh',
  },
  {
    value: 'sfx',
    label: 'Hiệu ứng âm thanh',
    shortLabel: 'Hiệu ứng',
    desc: 'Chữ hiệu ứng vẽ trên nền tranh',
  },
  {
    value: 'unknown',
    label: 'Chưa rõ',
    shortLabel: 'Chưa rõ',
    desc: 'Chữ ngoài bóng thoại hoặc chưa phân loại',
  },
];

const BUBBLE_TYPE_MAP: Record<BubbleType, BubbleTypeMeta> = Object.fromEntries(
  BUBBLE_TYPE_OPTIONS.map((item) => [item.value, item])
) as Record<BubbleType, BubbleTypeMeta>;

export function getBubbleTypeLabel(type: BubbleType): string {
  return BUBBLE_TYPE_MAP[type]?.label || type;
}

export function getBubbleTypeShortLabel(type: BubbleType): string {
  return BUBBLE_TYPE_MAP[type]?.shortLabel || type;
}

export function getReadingDirectionLabel(dir: ReadingDirection): string {
  return dir === 'ltr' ? 'Trái sang phải' : 'Phải sang trái';
}

export interface InpaintMethodMeta {
  value: InpaintMethod;
  label: string;
  desc: string;
  techHint: string;
  disabled?: boolean;
  comingSoon?: boolean;
}

export const INPAINT_METHOD_OPTIONS: InpaintMethodMeta[] = [
  {
    value: 'auto',
    label: 'Tự động (khuyên dùng)',
    desc: 'Tự chọn tô màu phẳng với nền đều và vá mượt với nền phức tạp.',
    techHint: 'auto',
  },
  {
    value: 'solid_fill',
    label: 'Tô màu phẳng',
    desc: 'Lấy màu trung vị của vùng nền xung quanh để phủ kín nét chữ.',
    techHint: 'solid_fill',
  },
  {
    value: 'opencv_telea',
    label: 'Vá láng giềng nhanh',
    desc: 'Vá nhanh từ các điểm ảnh lân cận, phù hợp nền chuyển nhẹ (OpenCV Telea).',
    techHint: 'opencv_telea',
  },
  {
    value: 'opencv_ns',
    label: 'Vá theo đường nét',
    desc: 'Khôi phục nền mượt theo đường nét liên tục quanh vùng chữ (OpenCV NS).',
    techHint: 'opencv_ns',
  },
  {
    value: 'lama',
    label: 'Vá nền thông minh LaMa',
    desc: 'Mô hình chuyên vá nền truyện tranh phức tạp.',
    techHint: 'lama',
    disabled: true,
    comingSoon: true,
  },
];

export function getInpaintMethodLabel(method: string): string {
  const found = INPAINT_METHOD_OPTIONS.find((m) => m.value === method);
  return found ? found.label : method;
}

export const REGION_CLASS_LABELS: Record<string, string> = {
  uniform_white: 'Nền trắng đồng nhất',
  uniform_solid: 'Nền màu phẳng',
  simple_gradient: 'Nền chuyển sắc nhẹ',
  complex_bg: 'Nền tranh phức tạp',
};

export const REVIEW_REASON_FRIENDLY_LABELS: Record<
  string,
  { label: string; desc: string }
> = {
  ocr_low: {
    label: 'Chữ đọc thấp',
    desc: 'Độ tin cậy nhận dạng chữ dưới ngưỡng khuyến nghị.',
  },
  detection_low: {
    label: 'Khung có thể sai',
    desc: 'Độ tin cậy nhận diện khung thấp, nên kiểm tra lại viền khung.',
  },
  bubble_only: {
    label: 'Bóng không rõ chữ',
    desc: 'Phát hiện viền bóng thoại nhưng không tìm thấy hộp chữ riêng bên trong (bubble_only).',
  },
  text_bubble_orphan: {
    label: 'Chữ chưa rõ bóng thoại',
    desc: 'Phát hiện hộp chữ nhưng không khớp được viền bóng thoại bao quanh (text_bubble_orphan).',
  },
  text_free: {
    label: 'Chữ ngoài bóng thoại',
    desc: 'Chữ nằm trực tiếp trên nền tranh hoặc hiệu ứng.',
  },
  ocr_empty: {
    label: 'Chưa đọc được chữ',
    desc: 'Không nhận diện được ký tự nào trong vùng này.',
  },
  ocr_suspect: {
    label: 'Chữ có dấu hiệu lạ',
    desc: 'Phát hiện lặp ký tự hoặc mật độ bất thường.',
  },
  ocr_invalidated: {
    label: 'Chữ có thể sai',
    desc: 'Khung đã được chỉnh kích thước; hãy chạy đọc lại chữ hoặc tự sửa.',
  },
};

export const INPAINT_RISK_REASON_LABELS: Record<string, string> = {
  no_bubble_complex_bg: 'Chữ nằm trên nền tranh phức tạp, không có viền bóng thoại bao quanh',
  excessive_mask_ratio: 'Mặt nạ xóa chiếm tỷ lệ lớn so với khung chữ',
  bubble_only_border_risk: 'Nguy cơ chạm nét viền của bóng thoại',
  post_border_loss_reverted: 'Tự hoàn tác vì phát hiện mất nét viền tối sau khi thử xóa',
};

export function formatRiskReasonsFriendly(reasons?: string[]): string[] {
  if (!reasons || reasons.length === 0) return [];
  return reasons.map((r) => INPAINT_RISK_REASON_LABELS[r] || 'Vùng có rủi ro làm mất nét vẽ');
}

export function formatFriendlyInpaintError(err: unknown, fallback: string): string {
  if (err instanceof ApiError && err.status === 409) {
    return 'Phương pháp xóa chữ đã chọn hiện chưa khả dụng. Vui lòng chọn Tự động (khuyên dùng).';
  }
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}

export interface LanguageOptionMeta {
  value: string;
  label: string;
}

export const SOURCE_LANGUAGE_OPTIONS: LanguageOptionMeta[] = [
  { value: 'auto', label: 'Auto Detect (Tự nhận diện)' },
  { value: 'ja', label: 'Tiếng Nhật (Manga)' },
  { value: 'ko', label: 'Tiếng Hàn (Manhwa)' },
  { value: 'zh', label: 'Tiếng Trung (Manhua)' },
  { value: 'en', label: 'Tiếng Anh (Comic)' },
];

export const TARGET_LANGUAGE_OPTIONS: LanguageOptionMeta[] = [
  { value: 'vi', label: 'Tiếng Việt' },
  { value: 'en', label: 'Tiếng Anh' },
];

export function getSourceLanguageLabel(code?: string | null): string {
  const norm = (code || '').trim().toLowerCase();
  const found = SOURCE_LANGUAGE_OPTIONS.find((opt) => opt.value === norm);
  return found ? found.label : norm || 'Chưa rõ';
}

export function getTargetLanguageLabel(code?: string | null): string {
  const norm = (code || '').trim().toLowerCase();
  const found = TARGET_LANGUAGE_OPTIONS.find((opt) => opt.value === norm);
  return found ? found.label : norm || 'Chưa rõ';
}

/**
 * Single source of truth from `/api/v1/providers`: returns implemented OCR language codes,
 * or null when providersData has not been loaded yet.
 */
export function getSupportedOcrLanguages(
  providersData?: ProvidersListResponse
): string[] | null {
  if (!providersData) return null;
  if (Array.isArray(providersData.implemented_ocr_languages)) {
    return providersData.implemented_ocr_languages.map((l) => l.toLowerCase());
  }
  const langs = new Set<string>();
  for (const p of providersData.providers || []) {
    if (p.provider_type === 'ocr' && p.status === 'IMPLEMENTED') {
      for (const l of p.supported_languages || []) {
        langs.add(l.toLowerCase());
      }
    }
  }
  return Array.from(langs);
}

export function resolveEffectiveOcrLanguage(
  sourceLanguage?: string | null,
  providersData?: ProvidersListResponse
): string {
  const raw = (sourceLanguage || providersData?.default_source_language || 'ja')
    .trim()
    .toLowerCase();
  if (raw === 'auto' || raw === 'unknown' || raw === '') {
    return (providersData?.default_source_language || 'ja').trim().toLowerCase();
  }
  return raw;
}

export function isOcrLanguageSupported(
  sourceLanguage?: string | null,
  providersData?: ProvidersListResponse
): boolean {
  const supported = getSupportedOcrLanguages(providersData);
  if (supported === null) return true;
  const eff = resolveEffectiveOcrLanguage(sourceLanguage, providersData);
  return supported.includes(eff);
}

export function formatSourceLanguageOptionLabel(
  opt: LanguageOptionMeta,
  supportedOcrLanguages: string[] | null
): string {
  if (opt.value === 'auto') {
    return opt.label;
  }
  if (supportedOcrLanguages && !supportedOcrLanguages.includes(opt.value)) {
    return `${opt.label} — Sắp có`;
  }
  return opt.label;
}

export function formatFriendlyDetectError(
  err: unknown,
  fallback: string
): string {
  if (err instanceof ApiError && err.status === 409) {
    const msg = err.message || '';
    if (/NOT_IMPLEMENTED|rapidocr_/i.test(msg)) {
      return 'Ngôn ngữ nguồn của dự án hiện chưa hỗ trợ đọc chữ tự động (OCR). Hãy đổi Ngôn ngữ nguồn của dự án sang ngôn ngữ đã hỗ trợ (như Tiếng Nhật) rồi thử lại.';
    }
    if (/not found|weights/i.test(msg)) {
      return 'Chưa tải đủ gói dữ liệu nhận diện trên máy. Vui lòng kiểm tra phần hướng dẫn tải gói dữ liệu.';
    }
  }
  if (err instanceof Error && err.message) {
    if (/NOT_IMPLEMENTED|rapidocr_/i.test(err.message)) {
      return 'Ngôn ngữ nguồn của dự án hiện chưa hỗ trợ đọc chữ tự động (OCR). Hãy đổi Ngôn ngữ nguồn của dự án sang ngôn ngữ đã hỗ trợ rồi thử lại.';
    }
    return err.message;
  }
  return fallback;
}
