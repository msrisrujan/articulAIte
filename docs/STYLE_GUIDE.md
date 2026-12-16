# Style guide

The look of ArticulAIte. The tokens live in `frontend/src/app/styles.css`;
the components are [shadcn/ui](https://ui.shadcn.com/) (new-york style, zinc base) in
`frontend/src/components/ui`. When this guide and the code disagree, fix one of them in the
same change.

## Direction: quiet confidence

The app is a private rehearsal room for senior people. It should feel like a well-made
instrument, not a dashboard trying to impress: calm surfaces, one strong ink colour for
the next action, one accent for "you are here", and type that is easy to read for a long
report.

1. **Ink and paper.** Cool zinc neutrals. Content sits on a white panel that floats on a
   slightly darker canvas, the shadcn "inset" layout.
2. **One action colour, one accent.** Primary buttons are ink (near black in light, near
   white in dark). Indigo is the only accent: focus rings, the current page, selected
   choices, links, the question card and chart marks. Nothing else is coloured.
3. **Status is said, then coloured.** Green, amber and red appear only as tinted badges
   or messages, and always next to a word ("Ready", "Check", "Not verified"). Colour never
   carries information alone.
4. **Borders before shadows.** Cards and tables are a 1px border with at most `shadow-xs`.
   No heavy shadows, gradients only as a faint wash on the current question.
5. **Numbers are tabular.** Scores, times and tiles use tabular figures so they do not
   jump while they change.

## Colour tokens

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `canvas` | zinc 50 | darker than zinc 950 | behind the sidebar and content panel |
| `background` / `card` | white | zinc 950 / 900 | the content panel, cards, fields |
| `foreground` | zinc 950 | zinc 50 | body text |
| `muted-foreground` | zinc 600 (5.6:1) | zinc 400 | secondary text, captions |
| `primary` | zinc 900 | zinc 100 | primary button, brand mark |
| `brand` | indigo 600 (6.3:1) | indigo 300 | focus, current page, links, selection, charts |
| `success` / `warning` / `destructive` | emerald 700 / amber 700 / red 700 | 300–400 tints | badges, messages, destructive buttons |
| `border` / `input` | zinc 200 / 300 | white 10% / 16% | outlines |

Every text colour meets WCAG AA (4.5:1) on the surfaces and tinted badges it is used on, and
chart marks meet 3:1. The browser tests run axe on every screen in both themes.

## Type

- **Geist** (variable) for everything, **Geist Mono** for code, commands and timestamps.
  Both are bundled with the app; the page policy forbids fonts from other sites.
- Page title (`h1`): 28px, semibold, tight tracking. Section (`h2`): 18px semibold with
  generous space above. Sub-section (`h3`): 16px semibold. Body 16px (14px in fields and
  tables), line height 1.55.
- Table headers and tile labels: 12px, medium, upper case, wide tracking, muted.
- Score: 48px semibold tabular.

## Space, shape and layout

- 4px grid (Tailwind spacing). Sections are 40px apart; related controls 8–16px.
- Radius: 10px base (`--radius`), 8px buttons and fields, 14px cards.
- Content is at most 896px wide (`max-w-4xl`) and forms at most 672px (`.stack`), so
  lines stay readable.
- Sidebar: 256px, grouped into Practice, Labs, Library and Studio, each link with a
  Lucide icon. On a phone it becomes a scrolling row of links above the content.

## Components

Use the shadcn/ui component, never a bare element, for these:

| Need | Component | Notes |
| --- | --- | --- |
| Button | `Button` | `variant`: `default` (the one main action on a screen), `outline` (everything else, the default), `destructive`, `ghost`, `link`. Screens may also pass `className="primary"`, `"danger"` or `"link"`. |
| Text, number, date, file, check box, radio | `Input` | Check boxes and radios stay native controls in the brand colour. |
| Long text | `Textarea` | |
| Choice from a list | `NativeSelect` | A real `<select>`, so keyboard and screen readers behave as the browser does. |
| A number in a range | `Slider` | A real `<input type="range">` in the brand colour. Show the value beside its label in tabular figures and pass `aria-valuetext` with units. |
| Status word | `Badge` or `.badge badge-ok/warn/fail` | Always contains the word. |
| Grouped content | `Card` or `.card` | |
| Divider | `Separator` | |

Shared screen patterns have short class names in `styles.css`, each drawn with the same
tokens as the components: `.card`, `.notice` (an info message), `p.error` (an error
message), `.tag` (an outline badge), `.stack` and `.row` (layout), `ul.cards` (a list of
cards), `.mode-card` (a selectable card), `dl.tiles` (stat tiles), `.session-bar` (sticky
session controls), `.quick-feedback` (the main fixes, above the full
report), `.pause-slider` (a labelled slider with its value), `.confirm` (confirm a destructive action in place) and tables (every
table in a screen gets the shadcn Table look; wide ones go in `.table-scroll`). A link
placed directly in a `.row` of buttons is drawn as a small outline button.

To add another shadcn component, run `npx shadcn@latest add <name>` in `frontend/`
(`components.json` is set up), then check it does not inject `<style>` tags or load
anything from another site: the page policy in `backend/app/security/headers.py` refuses
both.

## Motion

Colour and shadow transitions of about 150ms on hover and focus. The recording dot pulses,
and stops when the system asks for reduced motion. No other animation.

## Accessibility rules that shape the look

- A visible 3px focus ring in the brand colour on every control.
- Every control has a visible label above it; placeholders are examples, never labels.
- The current page in the sidebar is shown by a raised background and icon colour, and
  `aria-current` from the router.
- Dark theme is a full theme, not an inversion: every token has its own dark value.
