import { BarChart3, Sparkles } from "lucide-react";

export function InsightPulseIllustration() {
  return (
    <div className="spoor-insight-pulse" aria-hidden="true">
      <span className="spoor-insight-pulse__orbit spoor-insight-pulse__orbit--outer" />
      <span className="spoor-insight-pulse__orbit spoor-insight-pulse__orbit--inner" />
      <span className="spoor-insight-pulse__signal spoor-insight-pulse__signal--one" />
      <span className="spoor-insight-pulse__signal spoor-insight-pulse__signal--two" />
      <span className="spoor-insight-pulse__signal spoor-insight-pulse__signal--three" />
      <span className="spoor-insight-pulse__core"><BarChart3 /></span>
      <Sparkles className="spoor-insight-pulse__spark" />
    </div>
  );
}
