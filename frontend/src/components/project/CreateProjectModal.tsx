import React, { useState } from 'react';
import { X, Sparkles } from 'lucide-react';
import { useCreateProject } from '@/hooks/useProjects';
import { useProviders } from '@/hooks/useBubbles';
import { ReadingDirection } from '@/types';
import {
  SOURCE_LANGUAGE_OPTIONS,
  TARGET_LANGUAGE_OPTIONS,
  formatSourceLanguageOptionLabel,
  getSupportedOcrLanguages,
  isOcrLanguageSupported,
} from '@/utils/bubbleLabels';

interface CreateProjectModalProps {
  isOpen: boolean;
  onClose: () => void;
}

export const CreateProjectModal: React.FC<CreateProjectModalProps> = ({
  isOpen,
  onClose,
}) => {
  const createProject = useCreateProject();
  const { data: providersData } = useProviders();
  const supportedOcrLangs = getSupportedOcrLanguages(providersData);

  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [sourceLanguage, setSourceLanguage] = useState('auto');
  const [targetLanguage, setTargetLanguage] = useState('vi');
  const [readingDirection, setReadingDirection] =
    useState<ReadingDirection>('rtl');
  const [translationStyle, setTranslationStyle] = useState('default');
  const [characterNotes, setCharacterNotes] = useState('');

  if (!isOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim()) return;

    await createProject.mutateAsync({
      title: title.trim(),
      description: description.trim() || null,
      source_language: sourceLanguage,
      target_language: targetLanguage,
      reading_direction: readingDirection,
      translation_style: translationStyle,
      character_notes: characterNotes.trim() || null,
    });

    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/60 animate-in fade-in duration-100">
      <div className="w-full max-w-lg bg-surface border-2 border-ink rounded-md p-6 shadow-hard-lg relative">
        <button
          onClick={onClose}
          className="absolute top-4 right-4 text-ink-soft hover:text-ink p-1 rounded border border-transparent hover:border-ink transition"
        >
          <X className="w-5 h-5" />
        </button>

        <h3 className="text-xl font-display font-extrabold text-ink flex items-center gap-2">
          <Sparkles className="w-5 h-5 text-primary" />
          <span>Tạo dự án truyện tranh mới</span>
        </h3>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
              Tên truyện / Dự án <span className="text-danger">*</span>
            </label>
            <input
              type="text"
              required
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="VD: One Piece, Jujutsu Kaisen..."
              className="w-full px-3.5 py-2.5 rounded-md bg-paper border-2 border-ink text-sm text-ink focus:border-ink focus:shadow-hard-xs outline-none transition"
            />
          </div>

          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
              Mô tả ngắn (Tùy chọn)
            </label>
            <textarea
              rows={2}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Mô tả tóm tắt nội dung bộ truyện..."
              className="w-full px-3.5 py-2 rounded-md bg-paper border-2 border-ink text-sm text-ink focus:border-ink focus:shadow-hard-xs outline-none transition"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
                Ngôn ngữ gốc
              </label>
              <select
                aria-label="Ngôn ngữ gốc"
                value={sourceLanguage}
                onChange={(e) => setSourceLanguage(e.target.value)}
                className="w-full px-3 py-2 rounded-md bg-paper border-2 border-ink text-sm text-ink outline-none"
              >
                {SOURCE_LANGUAGE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {formatSourceLanguageOptionLabel(opt, supportedOcrLangs)}
                  </option>
                ))}
              </select>
              {!isOcrLanguageSupported(sourceLanguage, providersData) && (
                <p
                  data-testid="create-project-coming-soon-hint"
                  className="mt-1 text-[11px] text-amber-800 font-medium leading-snug"
                >
                  Đọc chữ (OCR) cho ngôn ngữ này sắp có trong bản cập nhật tới.
                </p>
              )}
            </div>

            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
                Ngôn ngữ dịch
              </label>
              <select
                aria-label="Ngôn ngữ dịch"
                value={targetLanguage}
                onChange={(e) => setTargetLanguage(e.target.value)}
                className="w-full px-3 py-2 rounded-md bg-paper border-2 border-ink text-sm text-ink outline-none"
              >
                {TARGET_LANGUAGE_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    {opt.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
                Hướng đọc
              </label>
              <div className="flex rounded-md bg-paper p-1 border-2 border-ink text-xs font-bold">
                <button
                  type="button"
                  onClick={() => setReadingDirection('rtl')}
                  className={`flex-1 py-1.5 rounded transition ${
                    readingDirection === 'rtl'
                      ? 'bg-accent-yellow text-ink border-2 border-ink shadow-hard-xs'
                      : 'text-ink-soft hover:text-ink border-2 border-transparent'
                  }`}
                >
                  Phải sang Trái (RTL)
                </button>
                <button
                  type="button"
                  onClick={() => setReadingDirection('ltr')}
                  className={`flex-1 py-1.5 rounded transition ${
                    readingDirection === 'ltr'
                      ? 'bg-accent-yellow text-ink border-2 border-ink shadow-hard-xs'
                      : 'text-ink-soft hover:text-ink border-2 border-transparent'
                  }`}
                >
                  Trái sang Phải (LTR)
                </button>
              </div>
            </div>

            <div>
              <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
                Phong cách dịch
              </label>
              <select
                value={translationStyle}
                onChange={(e) => setTranslationStyle(e.target.value)}
                className="w-full px-3 py-2 rounded-md bg-paper border-2 border-ink text-sm text-ink outline-none"
              >
                <option value="default">Chuẩn (Tự nhiên)</option>
                <option value="shonen">Shonen (Sôi nổi, hào sảng)</option>
                <option value="seinen">Seinen (Trưởng thành, sâu lắng)</option>
                <option value="humor">Hài hước, dí dỏm</option>
              </select>
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
              Ghi chú xưng hô & nhân vật (Tùy chọn)
            </label>
            <textarea
              rows={3}
              value={characterNotes}
              onChange={(e) => setCharacterNotes(e.target.value)}
              placeholder="VD: Luffy xưng 'tôi - cậu', xưng 'mày - tao' với hải tặc địch..."
              className="w-full px-3.5 py-2 rounded-md bg-paper border-2 border-ink text-sm text-ink focus:border-ink focus:shadow-hard-xs outline-none transition"
            />
          </div>

          <div className="pt-2 flex justify-end space-x-3">
            <button
              type="button"
              onClick={onClose}
              className="btn-manga bg-surface text-ink px-4 py-2 text-sm"
            >
              Hủy
            </button>
            <button
              type="submit"
              disabled={createProject.isPending}
              className="btn-manga bg-primary text-white px-5 py-2 text-sm"
            >
              {createProject.isPending ? 'Đang tạo...' : 'Tạo dự án'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
