import { Activity } from "lucide-react";

export function Brand({ compact = false }) {
  return (
    <div className={`brand ${compact ? "brand-compact" : ""}`}>
      <div className="brand-mark">
        <Activity size={18} strokeWidth={2.5} />
      </div>
      {!compact && (
        <div>
          <strong>northstar</strong>
          <span>MARKET SCANNER</span>
        </div>
      )}
    </div>
  );
}
