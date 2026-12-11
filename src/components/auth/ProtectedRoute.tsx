import React from 'react';
import { Navigate, useLocation } from 'react-router-dom';
import { useAuthContext } from '@/context/AuthContext';
import { Loader2 } from 'lucide-react';

interface Props {
  children: React.ReactNode;
  adminOnly?: boolean;
}

const ProtectedRoute = ({ children, adminOnly = false }: Props) => {
  const { user, loading } = useAuthContext();
  const location = useLocation();

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <Loader2 className="animate-spin text-blue-500" size={24} />
      </div>
    );
  }

  if (!user) {
    return (
      <Navigate
        to="/login"
        state={{ from: location, reason: adminOnly ? "admin-required" : "auth-required" }}
        replace
      />
    );
  }

  if (adminOnly && user.role !== 'admin') {
    return (
      <Navigate
        to="/settings#settings-profile"
        state={{ from: location, reason: "admin-required" }}
        replace
      />
    );
  }

  return <>{children}</>;
};

export default ProtectedRoute;
