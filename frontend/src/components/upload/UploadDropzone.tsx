import React, { useRef, useState } from 'react';
import { UploadCloud, FolderUp, FileImage } from 'lucide-react';
import { useUploadQueueStore } from '@/stores/uploadQueueStore';

export const UploadDropzone: React.FC = () => {
  const { addFiles, isUploading } = useUploadQueueStore();
  const [isDragOver, setIsDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const folderInputRef = useRef<HTMLInputElement>(null);

  const handleDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    if (!isUploading) setIsDragOver(true);
  };

  const handleDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragOver(false);
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    e.stopPropagation();
    setIsDragOver(false);
    if (isUploading) return;

    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const droppedFiles = Array.from(e.dataTransfer.files);
      addFiles(droppedFiles);
    }
  };

  const handleFileInput = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      addFiles(Array.from(e.target.files));
      e.target.value = '';
    }
  };

  return (
    <div
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={`rounded-md border-2 border-dashed p-8 text-center transition-all duration-150 bg-clean ${
        isDragOver
          ? 'border-primary bg-accent-yellow/20 shadow-hard-sm'
          : 'border-ink bg-surface hover:bg-paper/60'
      }`}
    >
      <input
        ref={fileInputRef}
        type="file"
        multiple
        accept=".png,.jpg,.jpeg,.webp"
        onChange={handleFileInput}
        className="hidden"
      />
      {/* Folder input for browsers supporting webkitdirectory */}
      <input
        ref={folderInputRef}
        type="file"
        multiple
        // @ts-expect-error webkitdirectory standard attribute
        webkitdirectory=""
        directory=""
        onChange={handleFileInput}
        className="hidden"
      />

      <div className="flex flex-col items-center justify-center space-y-3">
        <div
          className={`w-14 h-14 rounded-md border-2 border-ink flex items-center justify-center transition shadow-hard-xs ${
            isDragOver
              ? 'bg-primary text-white'
              : 'bg-accent-yellow text-ink'
          }`}
        >
          <UploadCloud className="w-7 h-7" />
        </div>

        <div>
          <h4 className="text-base font-display font-bold text-ink">
            Kéo thả ảnh hoặc cả thư mục vào đây
          </h4>
          <p className="text-xs text-ink-soft mt-1">
            Hỗ trợ PNG, JPG/JPEG, WEBP (Bao gồm webtoon dài 10.000px+) • Tối đa 50MB/ảnh
          </p>
        </div>

        <div className="flex items-center space-x-3 pt-2">
          <button
            type="button"
            disabled={isUploading}
            onClick={() => fileInputRef.current?.click()}
            className="btn-manga bg-surface text-ink px-4 py-2 text-xs"
          >
            <FileImage className="w-4 h-4 mr-1.5" />
            <span>Chọn tệp ảnh lẻ</span>
          </button>

          <button
            type="button"
            disabled={isUploading}
            onClick={() => folderInputRef.current?.click()}
            className="btn-manga bg-accent-yellow text-ink px-4 py-2 text-xs"
          >
            <FolderUp className="w-4 h-4 mr-1.5" />
            <span>Chọn cả thư mục</span>
          </button>
        </div>
      </div>
    </div>
  );
};
