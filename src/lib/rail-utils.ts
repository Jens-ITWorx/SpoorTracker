import { Train } from '@/types/rail';

export const getPunctualityColor = (score: number) => {
  if (score >= 95) return 'text-emerald-600';
  if (score >= 90) return 'text-blue-600';
  if (score >= 80) return 'text-amber-600';
  return 'text-rose-600';
};

export const getStatusColor = (status: string) => {
  switch (status) {
    case 'On Time': return 'bg-emerald-500';
    case 'Delayed': return 'bg-amber-500';
    case 'Cancelled': return 'bg-rose-500';
    default: return 'bg-slate-500';
  }
};

export const getOccupancyLabel = (level: string) => {
  switch (level) {
    case 'Low': return 'Quiet';
    case 'Medium': return 'Moderate';
    case 'High': return 'Busy';
    case 'Full': return 'Very Busy';
    default: return 'Unknown';
  }
};

export const formatDelay = (delay: number) => {
  if (delay === 0) return 'On Time';
  return `+${delay}m`;
};

export const getNetworkHealth = (trains: Train[]) => {
  const operational = trains.filter(t => t.status !== 'Cancelled' && t.status !== 'cancelled' && !t.canceled);
  if (operational.length === 0) return 100;
  const onTime = operational.filter(t => t.status === 'On Time').length;
  return Math.round((onTime / operational.length) * 100);
};
