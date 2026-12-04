import React, { useState, useEffect, useMemo } from 'react';
import { Play, Ban, Radio, AlertTriangle, Terminal, Clock, RefreshCw } from 'lucide-react';
import { useTriggerDemoJob } from '@/hooks/useChapters';
import { useJobProgress } from '@/hooks/useJobProgress';
import { useHealth } from '@/hooks/useHealth';

interface DemoJobCardProps {
  chapterId: string;
}

export const DemoJobCard: React.FC<DemoJobCardProps> = ({ chapterId }) => {
  const triggerDemo = useTriggerDemoJob(chapterId);
  const { data: health, isError: isHealthError } = useHealth();
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [pendingSeconds, setPendingSeconds] = useState(0);

  const {
    status,
    progress,
    currentStage,
    errorMessage,
    isConnected,
    cancelJob,
    isCancelling,
    isConnectingTimeout,
    connectingSeconds,
    resetProgress,
  } = useJobProgress(activeJobId);

  // Track pending duration to show worker guidance
  useEffect(() => {
    let timer: ReturnType<typeof setInterval> | null = null;
    if (status === 'pending') {
      timer = setInterval(() => {
        setPendingSeconds((s) => s + 1);
      }, 1000);
    } else {
      setPendingSeconds(0);
    }
    return () => {
      if (timer) clearInterval(timer);
    };
  }, [status]);

  const handleStartDemo = async () => {
    const newJob = await triggerDemo.mutateAsync({
      delay_per_stage_seconds: 0.8,
    });
    setActiveJobId(newJob.id);
  };

  const isRunning = status === 'running';
  const isPending = status === 'pending';
  const isBusy = isRunning || isPending;

  const showWorkerOfflineWarning =
    isPending && (pendingSeconds >= 3 || !health?.worker_online);

  // Diagnose reason if snapshot is delayed (> 8 seconds without initial snapshot)
  const diagnosticReason = useMemo(() => {
    if (isHealthError || !health) {
      return {
        title: 'Backend API không phản hồi',
        message:
          'Không thể kết nối đến máy chủ Backend (http://127.0.0.1:8000). Có thể server chưa bật hoặc cửa sổ PowerShell của API đang bị tạm dừng do nhấp chuột (QuickEdit Mode).',
        action: 'Nhấp chuột vào cửa sổ terminal Backend và bấm phím Esc (hoặc Enter) để giải phóng.',
        command: 'python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload',
      };
    }
    if (!health.worker_online || health.active_workers === 0) {
      return {
        title: 'Worker Process đang Offline',
        message:
          'Backend API đang chạy nhưng chưa phát hiện Worker process nào để tiếp nhận job từ hàng đợi SQLite.',
        action: 'Mở một cửa sổ PowerShell mới tại thư mục gốc và chạy Worker:',
        command: 'cd backend; .\\.venv\\Scripts\\python.exe -m app.pipeline.worker',
      };
    }
    return {
      title: 'Cửa sổ console có thể đang bị tạm dừng (QuickEdit Mode)',
      message:
        'Backend và Worker đều đang online, nhưng chưa nhận được dữ liệu snapshot của Job sau hơn 8 giây. Rất có thể cửa sổ console API hoặc Worker đang ở chế độ Select do click chuột.',
      action: 'Nhấp vào cửa sổ terminal API / Worker và bấm phím Esc (hoặc Enter) để tiếp tục.',
      command: null,
    };
  }, [isHealthError, health]);

  return (
    <div className="manga-panel p-5">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b-2 border-ink">
        <div>
          <div className="flex items-center gap-2">
            <span className="badge-manga bg-accent-yellow text-ink">
              Mô phỏng • Chưa phải AI
            </span>
            <span className="text-xs text-ink-soft">Hàng đợi SQLite + Worker Process</span>
          </div>
          <h4 className="text-base font-display font-extrabold text-ink mt-1">
            Chạy tiến trình dịch thử nghiệm (Demo Job)
          </h4>
        </div>

        <div className="flex items-center space-x-2">
          {isBusy && !isConnectingTimeout ? (
            <button
              onClick={cancelJob}
              disabled={isCancelling}
              className="btn-manga bg-danger text-white text-xs px-3.5 py-1.5"
            >
              <Ban className="w-3.5 h-3.5 mr-1" />
              <span>{isCancelling ? 'Đang hủy...' : 'Hủy tiến trình'}</span>
            </button>
          ) : isConnectingTimeout ? (
            <button
              onClick={() => {
                resetProgress();
                setActiveJobId(null);
              }}
              className="btn-manga bg-accent-yellow text-ink text-xs px-3.5 py-1.5"
            >
              <RefreshCw className="w-3.5 h-3.5 mr-1" />
              <span>Đặt lại tiến trình</span>
            </button>
          ) : (
            <button
              onClick={handleStartDemo}
              disabled={triggerDemo.isPending}
              className="btn-manga bg-primary text-white text-xs px-4 py-2"
            >
              <Play className="w-3.5 h-3.5 fill-current mr-1" />
              <span>
                {triggerDemo.isPending ? 'Đang tạo job...' : 'Chạy Job thử nghiệm'}
              </span>
            </button>
          )}
        </div>
      </div>

      {/* Connection Timeout Diagnostic Banner */}
      {isConnectingTimeout && (
        <div className="mt-4 p-4 rounded-md border-2 border-ink bg-accent-yellow text-xs text-ink space-y-2.5 shadow-hard-xs">
          <div className="flex items-center justify-between">
            <div className="flex items-center space-x-2 font-bold text-ink">
              <AlertTriangle className="w-4 h-4 text-ink flex-shrink-0 animate-bounce" />
              <span>{diagnosticReason.title}</span>
            </div>
            <span className="badge-manga bg-paper text-ink">
              Quá {connectingSeconds}s chưa có phản hồi
            </span>
          </div>
          <p className="text-ink leading-relaxed">{diagnosticReason.message}</p>
          <div className="p-2.5 rounded bg-paper border-2 border-ink text-ink flex items-start space-x-2">
            <span className="font-bold flex-shrink-0">👉 Khắc phục:</span>
            <span>{diagnosticReason.action}</span>
          </div>
          {diagnosticReason.command && (
            <div className="p-2 rounded bg-paper font-mono text-[11px] text-ink flex items-center space-x-2 border-2 border-ink">
              <Terminal className="w-3.5 h-3.5 text-ink flex-shrink-0" />
              <span>{diagnosticReason.command}</span>
            </div>
          )}
        </div>
      )}

      {/* Worker Offline / Pending Warning */}
      {showWorkerOfflineWarning && !isConnectingTimeout && (
        <div className="mt-4 p-3.5 rounded-md border-2 border-ink bg-accent-yellow text-xs text-ink flex items-start space-x-3 shadow-hard-xs">
          <Clock className="w-4 h-4 text-ink flex-shrink-0 mt-0.5 animate-pulse" />
          <div className="flex-1 space-y-1.5">
            <div className="font-bold text-ink">
              Đang chờ Worker nhận job ({pendingSeconds}s)...
            </div>
            <p className="text-ink">
              Theo đúng Spec v3, job đang nằm trong hàng đợi SQLite. Nếu bạn chưa khởi động Worker process, hãy mở terminal mới và chạy:
            </p>
            <div className="p-2 rounded bg-paper font-mono text-[11px] text-ink flex items-center space-x-2 border-2 border-ink select-all">
              <Terminal className="w-3.5 h-3.5 text-ink flex-shrink-0" />
              <span>cd backend; .\.venv\Scripts\python.exe -m app.pipeline.worker</span>
            </div>
          </div>
        </div>
      )}

      {/* Progress & Stage Details */}
      {activeJobId && (
        <div className="mt-4 space-y-3">
          <div className="flex items-center justify-between text-xs font-bold">
            <div className="flex items-center space-x-2 text-ink">
              <Radio className={`w-3.5 h-3.5 ${isConnected ? 'text-accent-green' : 'text-ink-soft'}`} />
              <span className="flex items-center gap-1.5">
                <span>Trạng thái:</span>
                {isConnectingTimeout ? (
                  <span className="badge-manga bg-danger text-white">
                    CHẬM PHẢN HỒI ({connectingSeconds}s)
                  </span>
                ) : status === 'completed' ? (
                  <span className="badge-manga bg-accent-green text-ink">
                    COMPLETED
                  </span>
                ) : status === 'cancelled' ? (
                  <span className="badge-manga bg-paper text-ink">
                    CANCELLED
                  </span>
                ) : status === 'failed' ? (
                  <span className="badge-manga bg-danger text-white">
                    FAILED
                  </span>
                ) : status === 'pending' ? (
                  <span className="badge-manga bg-accent-blue text-ink">
                    PENDING
                  </span>
                ) : (
                  <span className="badge-manga bg-primary text-white">
                    {status.toUpperCase()}
                  </span>
                )}
              </span>
            </div>
            <span className="text-ink font-mono font-bold">{progress}%</span>
          </div>

          {/* Progress bar */}
          <div className="w-full h-3 rounded-md bg-paper border-2 border-ink overflow-hidden">
            <div
              className={`h-full border-r-2 border-ink transition-all duration-300 ${
                status === 'completed'
                  ? 'bg-accent-green'
                  : status === 'cancelled'
                  ? 'bg-accent-yellow'
                  : status === 'failed'
                  ? 'bg-danger'
                  : status === 'pending'
                  ? 'bg-accent-blue'
                  : 'bg-primary'
              }`}
              style={{ width: `${progress}%` }}
            />
          </div>

          <div className="text-xs text-ink-soft flex items-center justify-between pt-1">
            <span>
              Stage hiện tại:{' '}
              <span className="font-mono font-bold text-ink">
                {currentStage || (isConnectingTimeout ? 'Chưa thể kết nối snapshot...' : 'Đang chuẩn bị...')}
              </span>
            </span>
            <span className="text-[11px] text-ink-soft font-mono font-bold">
              Job ID: {activeJobId.slice(0, 8)}...
            </span>
          </div>

          {/* Error message banner if failed */}
          {status === 'failed' && (
            <div className="p-3 rounded-md border-2 border-danger bg-danger/10 text-xs text-danger font-bold flex items-center space-x-2">
              <AlertTriangle className="w-4 h-4 flex-shrink-0" />
              <span>{errorMessage || 'Tiến trình thất bại hoặc worker bị dừng.'}</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
