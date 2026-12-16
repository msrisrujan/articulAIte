import type { PresentationSetup } from "../../types/practice";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

export const EMPTY_PRESENTATION: PresentationSetup = {
  title: "",
  purpose: "",
  audience: "",
  outline: "",
  slide_text: "",
  target_minutes: 5,
};

export function presentationReady(p: PresentationSetup): boolean {
  return p.title.trim() !== "" && p.purpose.trim() !== "" && p.audience.trim() !== "";
}

interface Props {
  value: PresentationSetup;
  onChange: (next: PresentationSetup) => void;
}

/** What the user is about to rehearse. They type all of it; nothing here is generated. */
export function PresentationFields({ value, onChange }: Props) {
  const set = (patch: Partial<PresentationSetup>) => onChange({ ...value, ...patch });
  return (
    <fieldset className="stack plain-fieldset">
      <legend>Your presentation</legend>
      <label>
        Title
        <Input type="text" required maxLength={200} value={value.title} onChange={(e) => set({ title: e.target.value })} />
      </label>
      <label>
        Purpose: what should the audience decide, do or understand?
        <Textarea
          required
          rows={2}
          maxLength={1000}
          value={value.purpose}
          onChange={(e) => set({ purpose: e.target.value })}
        />
      </label>
      <label>
        Audience
        <Input
          type="text"
          required
          maxLength={500}
          value={value.audience}
          onChange={(e) => set({ audience: e.target.value })}
        />
      </label>
      <label>
        Target length in minutes (1 to 20)
        <Input
          type="number"
          min={1}
          max={20}
          value={value.target_minutes}
          onChange={(e) => set({ target_minutes: Math.min(20, Math.max(1, Number(e.target.value) || 5)) })}
        />
      </label>
      <label>
        Outline (optional)
        <Textarea
          rows={4}
          maxLength={4000}
          value={value.outline ?? ""}
          onChange={(e) => set({ outline: e.target.value })}
        />
      </label>
      <label>
        Slide text (optional). It is treated as your plan, never as something you said.
        <Textarea
          rows={4}
          maxLength={8000}
          value={value.slide_text ?? ""}
          onChange={(e) => set({ slide_text: e.target.value })}
        />
      </label>
    </fieldset>
  );
}
