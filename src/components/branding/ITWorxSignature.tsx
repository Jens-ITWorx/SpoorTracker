import { cn } from "@/lib/utils";

type ITWorxSignatureProps = {
  compact?: boolean;
  inverse?: boolean;
  className?: string;
};

export function ITWorxSignature({ compact = false, inverse = false, className }: ITWorxSignatureProps) {
  return (
    <span
      className={cn("spoor-owner-mark", compact && "is-compact", inverse && "is-inverse", className)}
      aria-label="ITWorx.tech"
    >
      <strong aria-hidden="true">ITWorx.tech</strong>
      {!compact && <small>Technologie door ITWorx.tech</small>}
    </span>
  );
}
