import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';
import {
  BubbleType,
  InpaintJobRequest,
  InpaintMethod,
  ProvidersListResponse,
} from '@/types';
import { ConfirmDialog } from '@/components/common/ConfirmDialog';
import { INPAINT_METHOD_OPTIONS } from '@/utils/bubbleLabels';

interface InpaintModalProps {
  isOpen: boolean;
  onClose: () => void;
  onConfirm: (payload: InpaintJobRequest) => void;
  isPending: boolean;
  errorMessage?: string | null;
  title: string;
  providersData?: ProvidersListResponse;
  defaultForce?: boolean;
  isInvalidated?: boolean;
  bubbleSummary?: {
    speechNarrationCount: number;
    sfxCount: number;
    unknownCount: number;
    ignoredCount: number;
    noBubbleCountByType?: Partial<Record<BubbleType, number>>;
    complexBgCountByType?: Partial<Record<BubbleType, number>>;
  };
}

const TYPE_OPTIONS: { value: BubbleType; label: string; desc: string }[] = [
  { value: 'speech', label: 'Thoại', desc: 'Lời thoại trong bóng nói (mặc định)' },
  { value: 'narration', label: 'Lời dẫn', desc: 'Khung dẫn chuyện (mặc định)' },
  { value: 'sfx', label: 'Hiệu ứng âm thanh', desc: 'Chữ hiệu ứng trên nền tranh' },
  { value: 'unknown', label: 'Chữ ngoài bóng thoại', desc: 'Vùng chữ chưa phân loại' },
];

export const InpaintModal: React.FC<InpaintModalProps> = ({
  isOpen,
  onClose,
  onConfirm,
  isPending,
  errorMessage,
  title,
  providersData,
  defaultForce = false,
  isInvalidated = false,
  bubbleSummary,
}) => {
  const [includeTypes, setIncludeTypes] = useState<BubbleType[]>([
    'speech',
    'narration',
  ]);
  const [method, setMethod] = useState<InpaintMethod>('auto');
  const [dilatePx, setDilatePx] = useState<number>(4);
  const [force, setForce] = useState<boolean>(defaultForce);
  const [advancedOpen, setAdvancedOpen] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setForce(defaultForce);
      setMethod('auto');
      setAdvancedOpen(false);
    }
  }, [isOpen, defaultForce]);

  const workerOnline = providersData?.worker_online ?? false;
  const inpProviderName =
    providersData?.default_inpainting_provider || 'opencv_inpaint';
  const inpProvider = providersData?.providers?.find(
    (p) => p.name === inpProviderName
  );
  const providerIssue =
    inpProvider &&
    (inpProvider.status !== 'IMPLEMENTED' ||
      !inpProvider.model_downloaded ||
      !inpProvider.healthy);

  const toggleType = (t: BubbleType) => {
    setIncludeTypes((prev) =>
      prev.includes(t) ? prev.filter((item) => item !== t) : [...prev, t]
    );
  };

  return (
    <ConfirmDialog
      isOpen={isOpen}
      onCancel={onClose}
      onConfirm={() =>
        onConfirm({
          include_types: includeTypes,
          method,
          dilate_px: dilatePx,
          force,
        })
      }
      title={title}
      description="Chọn các nhóm vùng cần xóa chữ. Những vùng đã bỏ qua sẽ tự động được giữ nguyên."
      confirmLabel={defaultForce ? 'Chạy lại xóa chữ' : 'Bắt đầu Xóa chữ'}
      cancelLabel="Hủy"
      tone="warning"
      hasChoices={true}
      isPending={isPending}
      disableConfirm={includeTypes.length === 0}
      maxWidthClass="max-w-lg"
      testId="inpaint-modal-dialog"
    >
      {isInvalidated && (
        <div
          data-testid="inpaint-modal-stale-notice"
          className="p-2.5 rounded border-2 border-amber-500 bg-amber-50 text-amber-950 text-xs space-y-0.5"
        >
          <div className="flex items-center gap-1.5 font-bold text-amber-900">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
            <span>Kết quả xóa chữ trước đó đã hết hiệu lực</span>
          </div>
          <p className="text-[11px] leading-snug">
            Khung vùng, nội dung hoặc thuật toán xử lý đã thay đổi. Hãy chạy lại để cập nhật ảnh xóa chữ mới.
          </p>
        </div>
      )}

      {!workerOnline && (
        <div className="p-2.5 rounded border-2 border-red-500 bg-red-50 text-red-950 space-y-1.5">
          <div className="flex items-center gap-1.5 font-bold text-xs text-red-800">
            <AlertCircle className="w-4 h-4 text-red-600 shrink-0" />
            <span>Tiến trình xử lý nền đang tắt</span>
          </div>
          <p className="text-[11px] leading-relaxed">
            Yêu cầu xóa chữ sẽ nằm chờ cho đến khi tiến trình nền hoạt động.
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

      {providerIssue && inpProvider && (
        <div className="p-2.5 rounded border-2 border-amber-500 bg-amber-50 text-amber-950 space-y-1.5 text-xs">
          <div className="flex items-center gap-1.5 font-bold text-amber-800">
            <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
            <span>Công cụ xóa chữ hiện chưa sẵn sàng trên máy</span>
          </div>
          <details className="text-[10px]">
            <summary className="cursor-pointer font-bold text-amber-900">
              Chi tiết kỹ thuật
            </summary>
            <p className="mt-1 text-[11px]">{inpProvider.message}</p>
            <div className="mt-1 bg-paper p-1.5 rounded border border-amber-300 font-mono text-ink select-all">
              <code>
                {providersData?.download_command ||
                  'backend\\.venv\\Scripts\\python.exe scripts\\download_models.py'}
              </code>
            </div>
          </details>
        </div>
      )}

      {bubbleSummary && (() => {
        const selectedNoBubble = includeTypes.reduce(
          (sum, t) => sum + (bubbleSummary.noBubbleCountByType?.[t] ?? 0),
          0
        );
        const selectedComplex = includeTypes.reduce(
          (sum, t) => sum + (bubbleSummary.complexBgCountByType?.[t] ?? 0),
          0
        );
        return (
        <div className="space-y-2">
          <div className="p-2 rounded border border-ink/30 bg-paper text-[11px] flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="font-bold text-ink">
              Thoại &amp; lời dẫn: {bubbleSummary.speechNarrationCount}
            </span>
            <span className="text-ink-soft">Hiệu ứng: {bubbleSummary.sfxCount}</span>
            <span className="text-ink-soft">
              Ngoài bóng thoại: {bubbleSummary.unknownCount}
            </span>
            <span className="text-amber-800 font-bold">
              Đã bỏ qua: {bubbleSummary.ignoredCount}
            </span>
          </div>

          {(selectedNoBubble > 0 || selectedComplex > 0) && (
            <div
              data-testid="inpaint-modal-risk-warning"
              className="p-2 rounded border-2 border-amber-500 bg-amber-50 text-amber-950 text-[11px] space-y-1"
            >
              <div className="flex items-center gap-1.5 font-bold text-amber-900">
                <AlertTriangle className="w-3.5 h-3.5 text-amber-600 shrink-0" />
                <span>Cảnh báo vùng có rủi ro trong nhóm đã chọn</span>
              </div>
              <p className="leading-snug">
                {selectedNoBubble > 0
                  ? `Có ${selectedNoBubble} vùng chữ nằm ngoài viền bóng thoại`
                  : ''}
                {selectedNoBubble > 0 && selectedComplex > 0 ? ' và ' : ''}
                {selectedComplex > 0
                  ? `${selectedComplex} vùng nền tranh phức tạp`
                  : ''}
                . Ở chế độ Tự động, những vùng có nguy cơ chạm nét vẽ sẽ được tự động giữ lại để bạn kiểm tra và xác nhận riêng từng vùng.
              </p>
            </div>
          )}
        </div>
        );
      })()}

      {errorMessage && (
        <div
          role="alert"
          className="p-2.5 rounded border-2 border-danger bg-red-50 text-red-900 text-xs font-bold"
        >
          {errorMessage}
        </div>
      )}

      {/* Bubble Types */}
      <div className="space-y-1.5">
        <div className="text-xs font-bold text-ink-soft uppercase tracking-wider">
          Loại vùng cần xóa chữ
        </div>
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
          {TYPE_OPTIONS.map((opt) => {
            const checked = includeTypes.includes(opt.value);
            return (
              <label
                key={opt.value}
                className={`flex items-start gap-2 p-2 rounded border-2 cursor-pointer transition select-none ${
                  checked
                    ? 'border-ink bg-accent-yellow/20'
                    : 'border-ink/30 bg-paper hover:bg-surface'
                }`}
              >
                <input
                  type="checkbox"
                  aria-label={opt.label}
                  checked={checked}
                  onChange={() => toggleType(opt.value)}
                  className="mt-0.5 rounded border-ink text-ink focus:ring-ink"
                />
                <div>
                  <div className="text-xs font-extrabold text-ink">
                    {opt.label}
                  </div>
                  <div className="text-[10px] text-ink-soft">{opt.desc}</div>
                </div>
              </label>
            );
          })}
        </div>
      </div>

      {/* Method Selection: Only Auto visible by default, others under Nâng cao */}
      <div className="space-y-2 pt-1 border-t border-ink/20">
        <div className="flex items-center justify-between gap-2">
          <div>
            <div className="text-xs font-bold text-ink-soft uppercase tracking-wider">
              Phương pháp vá nền
            </div>
            <div className="text-xs font-extrabold text-ink mt-0.5">
              {INPAINT_METHOD_OPTIONS.find((m) => m.value === method)?.label}
            </div>
            <div className="text-[11px] text-ink-soft">
              {INPAINT_METHOD_OPTIONS.find((m) => m.value === method)?.desc}
            </div>
          </div>

          <button
            type="button"
            data-testid="inpaint-advanced-toggle"
            aria-expanded={advancedOpen}
            onClick={() => setAdvancedOpen((v) => !v)}
            className="px-2.5 py-1 rounded border border-ink bg-paper hover:bg-surface text-xs font-bold text-ink flex items-center gap-1 shrink-0"
          >
            {advancedOpen ? (
              <ChevronDown className="w-3.5 h-3.5" />
            ) : (
              <ChevronRight className="w-3.5 h-3.5" />
            )}
            <span>Nâng cao</span>
          </button>
        </div>

        {advancedOpen && (
          <div
            data-testid="inpaint-advanced-panel"
            className="p-2.5 rounded border-2 border-ink/40 bg-paper space-y-2.5"
          >
            <div className="space-y-1.5" role="radiogroup" aria-label="Chọn phương pháp vá nền">
              {INPAINT_METHOD_OPTIONS.map((opt) => {
                const selected = method === opt.value;
                return (
                  <label
                    key={opt.value}
                    title={`Mã phương pháp: ${opt.techHint}`}
                    className={`flex items-start gap-2 p-2 rounded border transition select-none ${
                      opt.disabled
                        ? 'opacity-60 cursor-not-allowed border-ink/20 bg-surface'
                        : selected
                        ? 'border-ink bg-accent-yellow/25 cursor-pointer'
                        : 'border-ink/30 bg-surface hover:border-ink cursor-pointer'
                    }`}
                  >
                    <input
                      type="radio"
                      name="inpaint_method"
                      value={opt.value}
                      checked={selected}
                      disabled={Boolean(opt.disabled)}
                      onChange={() => {
                        if (!opt.disabled) setMethod(opt.value);
                      }}
                      className="mt-0.5 text-ink focus:ring-ink"
                    />
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-extrabold text-ink">
                          {opt.label}
                        </span>
                        {opt.comingSoon && (
                          <span className="badge-manga bg-surface text-ink-soft text-[9px] px-1.5 py-0">
                            Sắp có
                          </span>
                        )}
                      </div>
                      <p className="text-[10px] text-ink-soft mt-0.5">{opt.desc}</p>
                    </div>
                  </label>
                );
              })}
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 pt-1 border-t border-ink/15">
              <div className="p-2 rounded border border-ink/30 bg-surface space-y-1">
                <div className="flex items-center justify-between text-xs font-bold">
                  <label
                    htmlFor="inpaint-dilate-input"
                    title="Độ giãn vùng che nét chữ (px)"
                  >
                    Độ giãn vùng xóa
                  </label>
                  <span className="font-mono">{dilatePx}</span>
                </div>
                <input
                  id="inpaint-dilate-input"
                  type="range"
                  min={0}
                  max={16}
                  step={1}
                  value={dilatePx}
                  onChange={(e) => setDilatePx(Number(e.target.value))}
                  className="w-full accent-ink"
                />
              </div>

              <label className="p-2 rounded border border-ink/30 bg-surface flex items-center gap-2 text-xs font-bold cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={force}
                  onChange={(e) => setForce(e.target.checked)}
                  className="rounded border-ink text-ink focus:ring-ink"
                />
                <span>Tính lại từ đầu</span>
              </label>
            </div>
          </div>
        )}
      </div>
    </ConfirmDialog>
  );
};
