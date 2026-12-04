import React, { useEffect, useState } from 'react';
import { AlertCircle, AlertTriangle } from 'lucide-react';
import { DetectMode, ProvidersListResponse } from '@/types';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import {
  formatFriendlyDetectError,
  getSourceLanguageLabel,
  getSupportedOcrLanguages,
  isOcrLanguageSupported,
  resolveEffectiveOcrLanguage,
} from '@/utils/bubbleLabels';

interface DetectModalProps {
  isOpen: boolean;
  onClose: () => void;
  onConfirm: (mode: DetectMode) => void;
  isPending: boolean;
  errorMessage?: string | null;
  title: string;
  providersData?: ProvidersListResponse;
  sourceLanguage?: string | null;
  projectId?: string;
}

export const DetectModal: React.FC<DetectModalProps> = ({
  isOpen,
  onClose,
  onConfirm,
  isPending,
  errorMessage,
  title,
  providersData,
  sourceLanguage,
  projectId,
}) => {
  const [mode, setMode] = useState<DetectMode>('keep_manual');

  useEffect(() => {
    if (isOpen) {
      setMode('keep_manual');
    }
  }, [isOpen]);

  const workerOnline = providersData?.worker_online ?? false;
  const supportedOcrLangs = getSupportedOcrLanguages(providersData);
  const effectiveLang = resolveEffectiveOcrLanguage(sourceLanguage, providersData);
  const ocrSupported = isOcrLanguageSupported(sourceLanguage, providersData);
  const supportedLangLabels = (supportedOcrLangs || ['ja'])
    .map((code) => getSourceLanguageLabel(code))
    .join(', ');

  const detProvider = providersData?.providers?.find(
    (p) => p.name === providersData.default_detection_provider
  );
  const ocrProvider = providersData?.providers?.find(
    (p) =>
      p.provider_type === 'ocr' &&
      p.supported_languages.map((l) => l.toLowerCase()).includes(effectiveLang)
  );
  const missingModels = [detProvider, ocrSupported ? ocrProvider : undefined].filter(
    (p) => p && !p.model_downloaded
  );
  const isModelDownloaded = missingModels.length === 0;
  const isResetAll = mode === 'reset_all';
  const friendlyErr = errorMessage
    ? formatFriendlyDetectError(new Error(errorMessage), errorMessage)
    : null;

  return (
    <ConfirmDialog
      isOpen={isOpen}
      onCancel={onClose}
      onConfirm={() => onConfirm(mode)}
      title={title}
      description="Chọn cách xử lý với các khung và nội dung chữ bạn đã chỉnh sửa trên trang."
      confirmLabel={isResetAll ? 'Xác nhận làm mới toàn bộ' : 'Bắt đầu nhận diện'}
      cancelLabel="Hủy"
      tone={isResetAll ? 'danger' : 'default'}
      hasChoices={true}
      disableConfirm={!ocrSupported || !isModelDownloaded}
      isPending={isPending}
      testId="detect-confirm-dialog"
    >
      {!ocrSupported && (
        <div
          role="alert"
          data-testid="detect-unsupported-lang-alert"
          className="p-3 rounded border-2 border-amber-600 bg-amber-50 text-amber-950 space-y-1.5"
        >
          <div className="flex items-center gap-1.5 font-extrabold text-xs text-amber-900">
            <AlertTriangle className="w-4 h-4 text-amber-700 shrink-0" />
            <span>
              Chưa thể nhận diện chữ cho {getSourceLanguageLabel(sourceLanguage)}
            </span>
          </div>
          <p className="text-[11px] leading-relaxed">
            Tính năng đọc chữ tự động (OCR) cho ngôn ngữ này hiện chưa được hỗ trợ trong phiên bản hiện tại (hệ thống hiện mới hỗ trợ: <strong>{supportedLangLabels}</strong>).
          </p>
          <p className="text-[11px] leading-relaxed text-amber-900">
            <strong>Cách xử lý:</strong> Nếu trang truyện của bạn thực chất là{' '}
            <strong>{supportedLangLabels}</strong>, hãy vào trang chi tiết dự án để đổi{' '}
            <strong>Ngôn ngữ nguồn</strong> rồi thử lại.
          </p>
          {projectId && (
            <div>
              <a
                href={`/projects/${projectId}`}
                onClick={onClose}
                className="inline-flex items-center text-[11px] font-extrabold underline text-amber-900 hover:text-ink"
              >
                Mở chi tiết dự án để đổi ngôn ngữ →
              </a>
            </div>
          )}
        </div>
      )}
      {!workerOnline && (
        <div className="p-2.5 rounded border-2 border-red-500 bg-red-50 text-red-950 space-y-1.5">
          <div className="flex items-center gap-1.5 font-bold text-xs text-red-800">
            <AlertCircle className="w-4 h-4 text-red-600 shrink-0" />
            <span>Tiến trình xử lý nền đang tắt</span>
          </div>
          <p className="text-[11px] leading-relaxed">
            Yêu cầu sẽ nằm chờ cho đến khi tiến trình nền được bật lại.
          </p>
          <details className="text-[10px]">
            <summary className="cursor-pointer font-bold text-red-900">
              Xem lệnh khởi động kỹ thuật
            </summary>
            <div className="mt-1 bg-paper p-1.5 rounded border border-red-300 font-mono text-ink select-all">
              <code>
                {providersData?.worker_command ||
                  'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker'}
              </code>
            </div>
          </details>
        </div>
      )}

      {!isModelDownloaded && (
        <div className="p-2.5 rounded border-2 border-amber-500 bg-amber-50 text-amber-950 space-y-1.5">
          <div className="flex items-center gap-1.5 font-bold text-xs text-amber-800">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
            <span>Chưa tải đủ gói dữ liệu nhận diện trên máy</span>
          </div>
          <details className="text-[10px]">
            <summary className="cursor-pointer font-bold text-amber-900">
              Chi tiết tải gói nhận diện
            </summary>
            <p className="mt-1 text-[11px]">
              Thành phần còn thiếu: {missingModels.map((m) => m?.name).join(', ')}
            </p>
            <div className="mt-1 bg-paper p-1.5 rounded border border-amber-300 font-mono text-ink select-all">
              <code>
                {providersData?.download_command ||
                  'backend\\.venv\\Scripts\\python.exe scripts\\download_models.py'}
              </code>
            </div>
          </details>
        </div>
      )}

      {friendlyErr && (
        <div className="p-2.5 rounded border-2 border-danger bg-red-50 text-red-900 text-xs font-bold">
          {friendlyErr}
        </div>
      )}

      <div className="space-y-2.5">
        <div className="text-xs font-bold text-ink-soft uppercase tracking-wider">
          Chế độ chạy
        </div>

        <label
          className={`flex items-start p-3 rounded border-2 cursor-pointer transition select-none ${
            mode === 'keep_manual'
              ? 'border-ink bg-accent-yellow/20 shadow-hard-xs'
              : 'border-ink/30 bg-paper hover:bg-surface'
          }`}
        >
          <input
            type="radio"
            name="detect_mode"
            value="keep_manual"
            checked={mode === 'keep_manual'}
            onChange={() => setMode('keep_manual')}
            className="mt-0.5 text-ink focus:ring-ink"
          />
          <div className="ml-3">
            <div className="text-xs font-extrabold text-ink">
              Giữ các chỉnh sửa thủ công (khuyên dùng)
            </div>
            <div className="text-[11px] text-ink-soft mt-0.5">
              Giữ nguyên các khung tự thêm, thứ tự đọc đã khóa, vùng đã bỏ qua và nội dung chữ đã tự sửa.
            </div>
          </div>
        </label>

        <label
          className={`flex items-start p-3 rounded border-2 cursor-pointer transition select-none ${
            mode === 'reset_all'
              ? 'border-danger bg-red-50 shadow-hard-xs'
              : 'border-ink/30 bg-paper hover:bg-surface'
          }`}
        >
          <input
            type="radio"
            name="detect_mode"
            value="reset_all"
            checked={mode === 'reset_all'}
            onChange={() => setMode('reset_all')}
            className="mt-0.5 text-danger focus:ring-danger"
          />
          <div className="ml-3">
            <div className="text-xs font-extrabold text-red-900">
              Làm mới toàn bộ
            </div>
            <div className="text-[11px] text-ink-soft mt-0.5">
              Xóa toàn bộ khung, thứ tự và nội dung chữ hiện tại (gồm cả khung đã sửa tay) rồi nhận diện lại từ đầu.
            </div>
          </div>
        </label>
      </div>
    </ConfirmDialog>
  );
};
