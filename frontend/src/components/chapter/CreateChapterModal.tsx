import React, { useState } from 'react';
import { X, PlusCircle } from 'lucide-react';
import { useCreateChapter } from '@/hooks/useChapters';

interface CreateChapterModalProps {
  projectId: string;
  nextChapterNumber: number;
  isOpen: boolean;
  onClose: () => void;
}

export const CreateChapterModal: React.FC<CreateChapterModalProps> = ({
  projectId,
  nextChapterNumber,
  isOpen,
  onClose,
}) => {
  const createChapter = useCreateChapter(projectId);

  const [title, setTitle] = useState(`Chapter ${nextChapterNumber}`);
  const [chapterNumber, setChapterNumber] = useState(nextChapterNumber);
  const [summary, setSummary] = useState('');

  if (!isOpen) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || chapterNumber < 1) return;

    await createChapter.mutateAsync({
      title: title.trim(),
      chapter_number: chapterNumber,
      summary: summary.trim() || null,
    });

    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-ink/60 animate-in fade-in duration-100">
      <div className="w-full max-w-md bg-surface border-2 border-ink rounded-md p-6 shadow-hard-lg relative">
        <button
          onClick={onClose}
          className="absolute top-4 right-4 text-ink-soft hover:text-ink p-1 rounded border border-transparent hover:border-ink transition"
        >
          <X className="w-5 h-5" />
        </button>

        <h3 className="text-xl font-display font-extrabold text-ink flex items-center gap-2">
          <PlusCircle className="w-5 h-5 text-primary" />
          <span>Thêm Chapter mới</span>
        </h3>

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div className="grid grid-cols-3 gap-3">
            <div className="col-span-1">
              <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
                Số Chapter <span className="text-danger">*</span>
              </label>
              <input
                type="number"
                min={1}
                required
                value={chapterNumber}
                onChange={(e) => {
                  const num = parseInt(e.target.value) || 1;
                  setChapterNumber(num);
                  if (title.startsWith('Chapter ')) {
                    setTitle(`Chapter ${num}`);
                  }
                }}
                className="w-full px-3 py-2 rounded-md bg-paper border-2 border-ink text-sm text-ink outline-none text-center font-bold"
              />
            </div>

            <div className="col-span-2">
              <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
                Tiêu đề Chapter <span className="text-danger">*</span>
              </label>
              <input
                type="text"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="VD: Hồi 1, Khởi đầu mới..."
                className="w-full px-3.5 py-2 rounded-md bg-paper border-2 border-ink text-sm text-ink outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-bold uppercase tracking-wider text-ink mb-1.5">
              Tóm tắt nội dung (Tùy chọn)
            </label>
            <textarea
              rows={2}
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
              placeholder="Tóm tắt ngắn bối cảnh chapter..."
              className="w-full px-3.5 py-2 rounded-md bg-paper border-2 border-ink text-sm text-ink outline-none"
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
              disabled={createChapter.isPending}
              className="btn-manga bg-primary text-white px-5 py-2 text-sm"
            >
              {createChapter.isPending ? 'Đang tạo...' : 'Tạo Chapter'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
