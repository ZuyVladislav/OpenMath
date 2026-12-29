import { X } from "lucide-react";

export function CloseIcon() {
  return (
    <>
      <X size={16} className="om-close-icon" aria-hidden="true" />
      <span className="om-sr-only">✕</span>
    </>
  );
}
