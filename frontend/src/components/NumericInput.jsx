import { useState } from "react";

function formatNumber(val) {
  if (val === "" || val === null || val === undefined) return "";
  const num = Number(val);
  return Number.isFinite(num) ? String(val) : "";
}

/**
 * Controlled numeric input that preserves intermediate typing states (empty, "-", "1.")
 * without snapping back to defaults mid-keystroke.
 */
export function NumericInput({
  value,
  onChange,
  integer = false,
  allowNegative = false,
  fallback,
  disabled = false,
  ariaLabel,
  placeholder,
  required = false,
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState("");

  function handleChange(event) {
    const raw = event.target.value;
    const pattern = integer
      ? allowNegative
        ? /^-?\d*$/
        : /^\d*$/
      : allowNegative
      ? /^-?\d*\.?\d*$/
      : /^\d*\.?\d*$/;

    if (!pattern.test(raw)) return;

    setDraft(raw);
    if (raw === "" || raw === "-" || raw === "." || raw === "-.") {
      onChange("");
      return;
    }
    const parsed = Number(raw);
    if (Number.isFinite(parsed)) {
      onChange(parsed);
    }
  }

  function handleFocus() {
    setEditing(true);
    setDraft(formatNumber(value));
  }

  function handleBlur() {
    setEditing(false);
    if (draft === "" || draft === "-" || draft === "." || draft === "-.") {
      if (fallback !== undefined) {
        onChange(fallback);
        setDraft(String(fallback));
      } else {
        onChange("");
        setDraft("");
      }
      return;
    }
    const parsed = Number(draft);
    if (Number.isFinite(parsed)) {
      onChange(parsed);
      setDraft(String(parsed));
    } else if (fallback !== undefined) {
      onChange(fallback);
      setDraft(String(fallback));
    }
  }

  return (
    <input
      type="text"
      inputMode={integer ? "numeric" : "decimal"}
      value={editing ? draft : formatNumber(value)}
      onChange={handleChange}
      onFocus={handleFocus}
      onBlur={handleBlur}
      disabled={disabled}
      aria-label={ariaLabel}
      placeholder={placeholder}
      required={required}
    />
  );
}
