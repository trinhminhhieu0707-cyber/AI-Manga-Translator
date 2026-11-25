import { useQuery } from '@tanstack/react-query';
import { jobsApi } from '@/services/jobsApi';

export function useHealth() {
  return useQuery({
    queryKey: ['health'],
    queryFn: jobsApi.health,
    refetchInterval: 10000,
    retry: 1,
  });
}

