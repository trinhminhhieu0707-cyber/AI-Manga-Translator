import { useState, useEffect, useCallback, useRef } from 'react';
import { Job, JobStatus, WebSocketJobProgressMessage } from '@/types';
import { jobsApi } from '@/services/jobsApi';

export const WS_BASE_URL =
  import.meta.env.VITE_WS_BASE_URL || 'ws://127.0.0.1:8000/ws';

export interface UseJobProgressReturn {
  job: Job | null;
  status: JobStatus | 'connecting' | 'disconnected';
  progress: number;
  currentStage: string | null;
  errorMessage: string | null;
  isConnected: boolean;
  cancelJob: () => Promise<void>;
  isCancelling: boolean;
  isConnectingTimeout: boolean;
  connectingSeconds: number;
  hasSnapshot: boolean;
  resetProgress: () => void;
}

export function useJobProgress(jobId: string | null): UseJobProgressReturn {
  const [job, setJob] = useState<Job | null>(null);
  const [status, setStatus] = useState<JobStatus | 'connecting' | 'disconnected'>('disconnected');
  const [progress, setProgress] = useState<number>(0);
  const [currentStage, setCurrentStage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isConnected, setIsConnected] = useState<boolean>(false);
  const [isCancelling, setIsCancelling] = useState<boolean>(false);
  const [hasSnapshot, setHasSnapshot] = useState<boolean>(false);
  const [connectingSeconds, setConnectingSeconds] = useState<number>(0);

  const socketRef = useRef<WebSocket | null>(null);
  const pollingIntervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const lastUpdatedAtRef = useRef<string | null>(null);

  // Timer tracking seconds elapsed before receiving first snapshot
  useEffect(() => {
    if (!jobId || hasSnapshot) {
      setConnectingSeconds(0);
      return;
    }

    const timer = setInterval(() => {
      setConnectingSeconds((s) => s + 1);
    }, 1000);

    return () => clearInterval(timer);
  }, [jobId, hasSnapshot]);

  const resetProgress = useCallback(() => {
    if (pollingIntervalRef.current) {
      clearInterval(pollingIntervalRef.current);
      pollingIntervalRef.current = null;
    }
    if (socketRef.current) {
      socketRef.current.close();
      socketRef.current = null;
    }
    setJob(null);
    setStatus('disconnected');
    setProgress(0);
    setCurrentStage(null);
    setErrorMessage(null);
    setIsConnected(false);
    setHasSnapshot(false);
    setConnectingSeconds(0);
    lastUpdatedAtRef.current = null;
  }, []);

  // Safely apply updates only if incoming updated_at is newer or equal (Requirement 6)
  const applyUpdate = useCallback(
    (incoming: {
      status: JobStatus;
      progress: number;
      current_stage: string | null;
      error_message?: string | null;
      updated_at?: string | null;
    }) => {
      setHasSnapshot(true);

      if (incoming.updated_at && lastUpdatedAtRef.current) {
        const incomingTime = new Date(incoming.updated_at).getTime();
        const lastTime = new Date(lastUpdatedAtRef.current).getTime();
        // Ignore stale update that arrived out of order
        if (incomingTime < lastTime) {
          return;
        }
      }

      if (incoming.updated_at) {
        lastUpdatedAtRef.current = incoming.updated_at;
      }

      const safeStatus: JobStatus = incoming.status || 'pending';
      const safeProgress = Number.isFinite(incoming.progress) ? incoming.progress : 0;

      setStatus(safeStatus);
      setProgress(safeProgress);
      setCurrentStage(incoming.current_stage || null);
      setErrorMessage(incoming.error_message || null);

      setJob((prev) => ({
        id: jobId || prev?.id || '',
        chapter_id: prev?.chapter_id || null,
        page_id: prev?.page_id || null,
        parent_job_id: prev?.parent_job_id || null,
        job_type: prev?.job_type || 'demo',
        status: safeStatus,
        current_stage: incoming.current_stage || null,
        progress: safeProgress,
        error_message: incoming.error_message || null,
        retry_count: prev?.retry_count || 0,
        created_at: prev?.created_at || new Date().toISOString(),
        updated_at: incoming.updated_at || prev?.updated_at || new Date().toISOString(),
        is_simulation: true,
      }));

      // If job is in terminal state, clear polling interval and close socket
      if (['completed', 'failed', 'cancelled'].includes(safeStatus)) {
        if (pollingIntervalRef.current) {
          clearInterval(pollingIntervalRef.current);
          pollingIntervalRef.current = null;
        }
        if (socketRef.current && socketRef.current.readyState === WebSocket.OPEN) {
          socketRef.current.close();
        }
      }
    },
    [jobId]
  );

  // Initial fetch and WebSocket live connection
  useEffect(() => {
    if (!jobId) {
      resetProgress();
      return;
    }

    let isMounted = true;

    // 1. Initial snapshot fetch
    jobsApi
      .get(jobId)
      .then((data) => {
        if (!isMounted) return;
        applyUpdate(data);
      })
      .catch((err) => {
        console.warn('Initial job fetch failed, will rely on WebSocket/poller:', err);
      });

    // 2. Open WebSocket
    setStatus('connecting');
    const wsUrl = `${WS_BASE_URL}/jobs/${jobId}`;
    const ws = new WebSocket(wsUrl);
    socketRef.current = ws;

    ws.onopen = () => {
      if (isMounted) setIsConnected(true);
    };

    ws.onmessage = (event) => {
      if (!isMounted) return;
      try {
        const msg: WebSocketJobProgressMessage = JSON.parse(event.data);
        applyUpdate(msg);
      } catch (err) {
        console.warn('Invalid WebSocket message:', err);
      }
    };

    ws.onerror = () => {
      if (isMounted) setIsConnected(false);
    };

    ws.onclose = () => {
      if (isMounted) setIsConnected(false);
    };

    // 3. Fallback Polling (Requirement 5): polls every 1.5s as safety net
    pollingIntervalRef.current = setInterval(() => {
      if (!isMounted) return;
      jobsApi
        .get(jobId)
        .then((data) => {
          if (!isMounted) return;
          applyUpdate(data);
        })
        .catch((err) => {
          console.debug('Polling fetch error:', err);
        });
    }, 1500);

    return () => {
      isMounted = false;
      if (pollingIntervalRef.current) {
        clearInterval(pollingIntervalRef.current);
        pollingIntervalRef.current = null;
      }
      if (socketRef.current) {
        socketRef.current.close();
        socketRef.current = null;
      }
      setIsConnected(false);
    };
  }, [jobId, applyUpdate, resetProgress]);

  const cancelJob = useCallback(async () => {
    if (!jobId) return;
    setIsCancelling(true);
    try {
      const res = await jobsApi.cancel(jobId);
      applyUpdate({
        status: res.status as JobStatus,
        progress,
        current_stage: 'DEMO_SIMULATED_CANCELLED',
        updated_at: new Date().toISOString(),
      });
    } finally {
      setIsCancelling(false);
    }
  }, [jobId, applyUpdate, progress]);

  const isConnectingTimeout = Boolean(jobId && !hasSnapshot && connectingSeconds >= 8);

  return {
    job,
    status,
    progress,
    currentStage,
    errorMessage,
    isConnected,
    cancelJob,
    isCancelling,
    isConnectingTimeout,
    connectingSeconds,
    hasSnapshot,
    resetProgress,
  };
}
