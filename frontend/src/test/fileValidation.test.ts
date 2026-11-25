import { describe, it, expect } from 'vitest';
import { validateClientFile, MAX_FILE_SIZE_BYTES } from '@/utils/fileValidation';

describe('validateClientFile', () => {
  it('accepts valid PNG, JPG, JPEG, WEBP files', () => {
    const pngFile = new File(['dummy content'], 'test.png', { type: 'image/png' });
    const jpgFile = new File(['dummy content'], 'test.jpg', { type: 'image/jpeg' });
    const webpFile = new File(['dummy content'], 'test.webp', { type: 'image/webp' });

    expect(validateClientFile(pngFile).valid).toBe(true);
    expect(validateClientFile(jpgFile).valid).toBe(true);
    expect(validateClientFile(webpFile).valid).toBe(true);
  });

  it('rejects unsupported extensions like .txt, .pdf, .exe', () => {
    const txtFile = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    const res = validateClientFile(txtFile);
    expect(res.valid).toBe(false);
    expect(res.error).toContain('không được hỗ trợ');
  });

  it('rejects empty 0-byte files', () => {
    const emptyFile = new File([], 'empty.png', { type: 'image/png' });
    const res = validateClientFile(emptyFile);
    expect(res.valid).toBe(false);
    expect(res.error).toContain('Tệp rỗng');
  });

  it('rejects files exceeding 50MB limit', () => {
    const largeFile = new File([''], 'huge.png', { type: 'image/png' });
    Object.defineProperty(largeFile, 'size', { value: MAX_FILE_SIZE_BYTES + 1024 });

    const res = validateClientFile(largeFile);
    expect(res.valid).toBe(false);
    expect(res.error).toContain('vượt quá giới hạn');
  });
});

