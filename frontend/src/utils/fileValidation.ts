export interface ClientValidationResult {
  valid: boolean;
  error?: string;
}

export const ALLOWED_EXTENSIONS = ['.png', '.jpg', '.jpeg', '.webp'];
export const ALLOWED_MIME_TYPES = ['image/png', 'image/jpeg', 'image/webp'];
export const MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024; // 50MB

export function validateClientFile(file: File): ClientValidationResult {
  const ext = '.' + file.name.split('.').pop()?.toLowerCase();

  if (!ALLOWED_EXTENSIONS.includes(ext)) {
    return {
      valid: false,
      error: `Định dạng '${ext}' không được hỗ trợ. Chỉ chấp nhận PNG, JPG, WEBP.`,
    };
  }

  if (file.type && !ALLOWED_MIME_TYPES.includes(file.type.toLowerCase())) {
    return {
      valid: false,
      error: `MIME type '${file.type}' không hợp lệ.`,
    };
  }

  if (file.size > MAX_FILE_SIZE_BYTES) {
    const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
    return {
      valid: false,
      error: `Dung lượng ${sizeMb}MB vượt quá giới hạn cho phép (tối đa 50MB).`,
    };
  }

  if (file.size === 0) {
    return {
      valid: false,
      error: 'Tệp rỗng (0 bytes).',
    };
  }

  return { valid: true };
}

