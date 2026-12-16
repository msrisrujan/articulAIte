import { useEffect, useRef, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

interface Props {
  label: string; // the button that starts the action, e.g. "Delete session"
  question: ReactNode; // what will happen, in words
  confirmLabel: string; // e.g. "Delete permanently"
  disabled?: boolean;
  /** When set, the user must type this exact phrase before the action is enabled. */
  phrase?: string;
  onConfirm: () => Promise<void> | void;
}

/**
 * A destructive action that always asks first. The question appears in place (no
 * browser pop-up), focus moves to Cancel, and Escape cancels.
 */
export function ConfirmButton({ label, question, confirmLabel, disabled, phrase, onConfirm }: Props) {
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const [typed, setTyped] = useState("");
  const cancelRef = useRef<HTMLButtonElement | null>(null);

  useEffect(() => {
    if (asking) cancelRef.current?.focus();
  }, [asking]);

  function close() {
    setAsking(false);
    setTyped("");
  }

  if (!asking) {
    return (
      <Button type="button" className="danger" disabled={disabled} onClick={() => setAsking(true)}>
        {label}
      </Button>
    );
  }
  return (
    <div
      className="confirm"
      role="group"
      aria-label={`Confirm: ${label}`}
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
      }}
    >
      <div className="confirm-question">{question}</div>
      {phrase && (
        <label>
          Type {phrase} to confirm
          <Input type="text" value={typed} autoComplete="off" onChange={(e) => setTyped(e.target.value)} />
        </label>
      )}
      <div className="row">
        <Button type="button" ref={cancelRef} disabled={busy} onClick={close}>
          Cancel
        </Button>
        <Button
          type="button"
          className="danger"
          disabled={busy || (phrase !== undefined && typed !== phrase)}
          onClick={() => {
            setBusy(true);
            void Promise.resolve(onConfirm()).finally(() => {
              setBusy(false);
              close();
            });
          }}
        >
          {busy ? "Working…" : confirmLabel}
        </Button>
      </div>
    </div>
  );
}
