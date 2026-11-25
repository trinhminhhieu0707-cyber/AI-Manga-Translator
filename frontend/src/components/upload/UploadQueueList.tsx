import React, { useState } from 'react';
import {
  X,
  Upload,
  CheckCircle2,
  AlertTriangle,
  Loader2,
} from 'lucide-react';
import { useUploadQueueStore } from '@/stores/uploadQueueStore';
import { useUploadPages } from '@/hooks/usePages';
import { UploadBatchResponse } from '@/types';

interface UploadQueueListProps {
  chapterId: string;
}

export const UploadQueueList: React.FC<UploadQueueListProps> = ({
  chapterId,
}) => {
  const {
    items,
    isUploading,
    removeFile,
    clearQueue,
    setUploading,
    markItemSuccess,
    markItemError,
  } = useUploadQueueStore();

  const uploadPages = useUploadPages(chapterId);
  const [batchResult, setBatchResult] = useState<UploadBatchResponse | null>(null);

  if (items.length === 0) return null;

  const validItems = items.filter((item) => !item.clientError);

  const handleStartUpload = async () => {
    if (validItems.length === 0 || isUploading) return;

    setUploading(true);
    setBatchResult(null);

    try {
      const filesToUpload = validItems.map((i) => i.file);
      const res = await uploadPages.mutateAsync(filesToUpload);
      setBatchResult(res);

      // Process rejected items from backend
      res.rejected.forEach((rej) => {
        const matched = items.find((i) => i.file.name === rej.filename);
        if (matched) {
          markItemError(matched.id, rej.reason);
        }
      });

      // Remove accepted files from queue
      res.accepted.forEach((acc) => {
        const matched = items.find((i) => i.file.name === acc.original_filename);
        if (matched) {
          markItemSuccess(matched.id);
          removeFile(matched.id);
        }
      });
    } catch (err: unknown) {
      console.error('Upload failed:', err);
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="mt-6 manga-panel p-5">
      <div className="flex items-center justify-between pb-4 border-b-2 border-ink">
        <div>
          <h4 className="text-sm font-display font-bold text-ink">
            Hàng đợi tải lên ({items.length} tệp)
          </h4>
          <p className="text-xs text-ink-soft mt-0.5">
            {validItems.length} tệp hợp lệ sẵn sàng gửi lên máy chủ
          </p>
        </div>

        <div className="flex items-center space-x-2">
          <button
            type="button"
            disabled={isUploading}
            onClick={clearQueue}
            className="btn-manga bg-surface text-danger text-xs px-3 py-1.5"
          >
            Xóa danh sách
          </button>

          <button
            type="button"
            disabled={validItems.length === 0 || isUploading}
            onClick={handleStartUpload}
            className="btn-manga bg-primary text-white text-xs px-4 py-2"
          >
            {isUploading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin mr-1.5" />
                <span>Đang tải lên...</span>
              </>
            ) : (
              <>
                <Upload className="w-4 h-4 mr-1.5" />
                <span>Tải lên {validItems.length} ảnh</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Batch summary if available */}
      {batchResult && (
        <div className="mt-4 p-3 rounded-md border-2 border-ink bg-paper text-xs text-ink space-y-1 shadow-hard-xs">
          <div className="font-bold flex items-center space-x-2">
            <span className="badge-manga bg-accent-green text-ink">
              Thành công: {batchResult.accepted.length}
            </span>
            {batchResult.rejected.length > 0 && (
              <span className="badge-manga bg-danger text-white">
                Bị từ chối: {batchResult.rejected.length}
              </span>
            )}
          </div>
        </div>
      )}

      {/* File queue items */}
      <div className="mt-4 space-y-2 max-h-72 overflow-y-auto pr-1">
        {items.map((item) => (
          <div
            key={item.id}
            className={`p-2.5 rounded-md border-2 border-ink flex items-center justify-between text-xs transition ${
              item.clientError
                ? 'bg-danger/10 text-danger'
                : 'bg-paper text-ink'
            }`}
          >
            <div className="flex items-center space-x-3 min-w-0">
              {item.previewUrl ? (
                <img
                  src={item.previewUrl}
                  alt={item.file.name}
                  className="w-9 h-9 rounded border-2 border-ink object-cover flex-shrink-0 bg-surface"
                />
              ) : (
                <div className="w-9 h-9 rounded border-2 border-ink bg-surface flex items-center justify-center flex-shrink-0">
                  <span className="text-[10px] font-bold">IMG</span>
                </div>
              )}

              <div className="min-w-0">
                <p className="font-bold truncate text-ink">{item.file.name}</p>
                <p className="text-[11px] text-ink-soft">
                  {(item.file.size / (1024 * 1024)).toFixed(2)} MB
                  {item.clientError && (
                    <span className="ml-2 text-danger font-bold">
                      • {item.clientError}
                    </span>
                  )}
                  {item.serverError && (
                    <span className="ml-2 text-danger font-bold">
                      • {item.serverError}
                    </span>
                  )}
                </p>
              </div>
            </div>

            <div className="flex items-center space-x-2 flex-shrink-0">
              {item.status === 'success' && (
                <CheckCircle2 className="w-4 h-4 text-accent-green" />
              )}
              {item.status === 'error' && (
                <AlertTriangle className="w-4 h-4 text-danger" />
              )}
              {item.status === 'uploading' && (
                <Loader2 className="w-4 h-4 animate-spin text-ink" />
              )}

              {!isUploading && (
                <button
                  type="button"
                  onClick={() => removeFile(item.id)}
                  className="p-1 rounded text-ink-soft hover:text-danger transition"
                >
                  <X className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
