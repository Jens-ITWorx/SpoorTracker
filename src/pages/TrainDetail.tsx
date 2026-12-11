import React from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import TrainDetailSheet from '@/components/dashboard/TrainDetailSheet';

const TrainDetail = () => {
  const { trainId } = useParams<{ trainId: string }>();
  const navigate = useNavigate();

  return (
    <div className="spoor-page bg-slate-50 dark:bg-slate-950">
      <div className="spoor-page-inner max-w-4xl">
        <TrainDetailSheet trainId={trainId || ''} onClose={() => navigate('/board')} />
      </div>
    </div>
  );
};

export default TrainDetail;
