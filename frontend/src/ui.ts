/** The interface's shape vocabulary: what a button looks like, what a section heading looks like.
 *
 *  ONE MODULE, not one per component, because these are the same kind of thing — a decision about
 *  appearance that more than one file needs and no file owns. Splitting them across the components
 *  that happen to render them means a file wanting both imports twice, and it makes "where is the
 *  shape decided" a question with two answers.
 *
 *  WHY STRINGS RATHER THAN COMPONENTS. The elements wearing these carry their own onClick,
 *  disabled, type, ref, aria and layout classes, and the headings are variously a <span>, a <div>
 *  and a <label> bound to an input — the element is load-bearing. Wrapping them would mean
 *  forwarding all of it and would turn a shape change into a rewrite of 124 call sites. A string
 *  swap changes what they look like and nothing about what they do.
 *
 *  Button.tsx and SectionLabel.tsx render exactly these, for new code that wants an element.
 */

/** What a button looks like.
 *
 *  There are 124 <button> elements here and no primitive behind any of them. The default shape was
 *  retyped sixteen times, its accent version five, its danger version four. Twenty-five buttons,
 *  three shapes, twenty-five places to edit and twenty-four to forget.
 *
 *  The visible symptom is not that they look wrong; it is that they drift. One picks up a hover the
 *  others never get, one keeps an old radius through a repaint, one is semibold where its neighbour
 *  in the same dialog is bold — every edit correct in isolation, the set slowly losing its family
 *  resemblance.
 *
 *  WIDTH AND FLEX ARE NOT IN HERE. A button in a dialog row is flex-1 and one in a sidebar is
 *  w-full; baking in either puts the wrong one in half the app. Those stay at the call site, where
 *  they describe the layout rather than the button.
 */
export const BTN = {
  /** The default: a raised control on a card surface. Dialog rows are made of these. */
  default: 'rounded-control border border-line-strong bg-card py-2 text-ui-xs font-semibold '
    + 'text-secondary transition-colors duration-150 hover:bg-card-hover',
  /** The one action a dialog is actually about. */
  primary: 'rounded-control border border-line-accent bg-accent-dim py-2 text-ui-xs font-bold '
    + 'text-accent transition-colors duration-150 hover:bg-card-active',
  /** Destructive, and it should look it. Hover is /20 rather than /24 because the fill is made
   *  from the SAME token as the ink on it, so a darker hover walks the ground toward the text.
   *  At /24 it measured 4.23:1 in dark - the one place a hover state was worse than its rest
   *  state, and invisible to every check until an ink was measured on its own fill. */
  danger: 'rounded-control border border-err/40 bg-err/16 py-2 text-ui-xs font-semibold '
    + 'text-err transition-colors duration-150 hover:bg-err/20',
  /** Full-width, in the sidebar or a panel: bigger type, primary ink. */
  sidebar: 'rounded-control border border-line-strong bg-card py-2 text-ui-sm font-semibold '
    + 'text-primary transition-colors duration-150 hover:border-line-accent hover:bg-card-hover',
} as const

// THE HOVER IS NEW ON SOME OF THESE, and that is the drift being repaired rather than a change
// smuggled in. Of the six full-width sidebar buttons, three carried the hover and three did not —
// the same button, in the same column, half of it reacting to the pointer. The dialog buttons had
// none at all. One definition means one answer, and the answer is that a button reacts.

/** The small uppercase heading that names a section.
 *
 *  There were FIVE specs for this, three of them visible in the 228px sidebar at once:
 *
 *      text-ui-2xs  bold      0.1em     Quick Groups, Run Controls, the grid header
 *      text-ui-xs   bold      0.06em    Status Key
 *      text-ui-xs   bold      0.05em    Edit Verification
 *      text-ui-2xs  bold      0.06em    the compact Status row
 *      text-ui-2xs  semibold  0.05em    the compact Edit Verification row
 *
 *  Each was written on its own and each looked right on its own. Together they read as five
 *  headings that don't quite match — which is the specific thing that makes an interface look
 *  unconsidered rather than plain: a reader cannot tell whether the differences mean anything, so
 *  they have to check, every time.
 *
 *  A heading that wants a different SIZE or WEIGHT is a new entry here, not a one-off at the call
 *  site. That is exactly how the five happened.
 */
// ONE STEP UP, BECAUSE THE WHOLE SCREEN WAS LIVING IN THREE SIZES. An independent review put it
// exactly: across the Dashboard, header, run controls, metrics, status bar, cards, key and log,
// the only sizes in use were 10, 11 and 12px — so hierarchy was carried entirely by weight, caps
// and colour, which is what makes a screen read as engineer-made even when it is consistent.
// The scale had a top half and nothing used it.
//
// AND THAT NOTE SAT HERE FOR MONTHS ABOVE A CONSTANT NOTHING IMPORTED. A later review checked:
// SECTION_LABEL and the SectionLabel component had ZERO importers anywhere in the app, thirty-two
// headings were still typed inline in six mutually-different specs, and this constant — the fix —
// was itself set to text-ui-xs, the middle of the very band it describes as the problem. The
// comment claimed a consolidation that had never been applied and a step up that had never been
// taken.
//
// Both are real now: 12px, and every heading routes through here. Twelve rather than 13.5 is the
// owner's call — enough that a heading reads as a heading instead of as another badge, without
// re-spacing the compact rows this interface is built around.
export const SECTION_LABEL =
  'text-ui-sm leading-none font-bold tracking-caps text-muted uppercase'

/** Labels the control directly beneath it, and owns the gap to it. */
export const FIELD_LABEL = `mb-1 block ${SECTION_LABEL}`

/** The environment marker in the header — DEV / BETA-PROD / PROD.
 *
 *  It wears the heading shape but is not one: it is a state badge, and its colour is set inline
 *  from the environment rather than from a token, because the three environments are told apart
 *  BY that colour. Named here rather than left inline so the "a heading is defined once" check
 *  does not have to carry an exception, and so the next person can see it was a decision. */
export const ENV_BADGE = 'text-ui-2xs font-extrabold tracking-caps uppercase'

/** A section heading that has to carry over a full grid — the catalogue's category rows.
 *
 *  Secondary ink rather than muted, and that difference is the whole reason it is separate. These
 *  sit directly above a thousand cards; a muted heading disappears into them. Everywhere a heading
 *  labels a panel or a control group, use SECTION_LABEL — this is only for a heading competing
 *  with a wall of content underneath it. Same size, so the hierarchy is unchanged; louder, so it
 *  survives the company it keeps. */
export const SECTION_LABEL_STRONG =
  'text-ui-sm leading-none font-bold tracking-caps text-secondary uppercase'

/** The column heads of a dense grid: a calendar's M T W T F S S, the time wheel's Hr / Min.
 *
 *  A SEPARATE STEP ON PURPOSE, and the reason is worth stating so nobody "consolidates" it away.
 *  These look like section headings — same caps, same weight, same colour — but they are not one.
 *  A section heading labels a region and has the whole width to do it in. These sit in a
 *  seven-column grid whose cells are sized to a two-character day, and taking them to 12px with
 *  the rest is how a calendar stops being seven columns wide.
 *
 *  So: same family, one step smaller, named rather than typed inline at four call sites. If you
 *  are labelling a REGION, use SECTION_LABEL; if you are labelling a COLUMN in something dense,
 *  use this. */
export const GRID_LABEL =
  'text-ui-2xs leading-none font-bold tracking-caps text-muted uppercase'

/** What a control looks like when it is switched off.
 *
 *  ONE STRING, because the alternative is what was here: ten controls each choosing their own
 *  `disabled:opacity-30/45/50/60`, measured between 1.57:1 and 2.92:1. Every one of them was
 *  below the 3:1 a control label needs, and not one was visible to any check — opacity is
 *  applied after the colours are resolved, so nothing measuring colour can see through it.
 *
 *  A COLOUR, NOT A FADE. --color-disabled is checked like every other ink. The cursor carries
 *  the "you cannot press this" message that the fade used to carry, and it says it more
 *  clearly, because a cursor cannot be mistaken for a rendering glitch.
 */
/** THE SIDEBAR'S ONE-LINE ROW SHELL — the Slack switch, the Claude indicator.
 *
 *  Named here because it was typed out twice, which the shape ratchet caught the moment the
 *  second one went in. Two rows sitting directly above one another have to be identical by
 *  construction rather than because two people wrote the same six classes; the first time they
 *  drift by a pixel of padding it reads as a mistake, and nothing in a diff would show it.
 *
 *  tip-row anchors an InfoTip's bubble to the ROW. Without it the bubble grows leftward from
 *  mid-row and is clipped by the sidebar's left edge — the reason both rows carry it. */
export const SIDEBAR_ROW =
  'tip-row flex items-center gap-1.5 rounded-panel border border-line-strong bg-card '
  + 'px-2.5 py-2 shadow-[var(--edge-highlight)]'

/** THE GLASS PANEL, named once. Two of them sit side by side on the Claude page — the
 *  conversation list and the conversation itself — and writing the same eight classes twice is
 *  exactly what the retyped-shapes ratchet counts. Panels blur; cards never do (see CLAUDE.md,
 *  rule 1), so this is deliberately the PANEL shape and not a card's. */
export const GLASS_PANEL =
  'rounded-panel border border-line-strong bg-panel shadow-[var(--edge-highlight)] '
  + 'backdrop-blur-md backdrop-saturate-140'

export const DISABLED = 'disabled:cursor-not-allowed disabled:text-disabled'
/** Disabled because something is IN FLIGHT, not because the action is unavailable.
 *
 *  Four controls wrote `disabled:cursor-wait disabled:cursor-not-allowed` - both cursors, in
 *  that order, on the same element. The later declaration wins, so the wait cursor never
 *  rendered once, anywhere, since the day it was written. The intent was right and worth
 *  keeping: a Cancel that has been pressed and is working is a different thing from a button
 *  that cannot be pressed at all, and the cursor is the only place the app said so.
 *
 *  One of the two had to go. This keeps `wait`, which is the one carrying the information,
 *  and gives it a name so the choice is made once rather than re-typed as a pair that
 *  cancels itself out.
 */
export const BUSY = 'disabled:cursor-wait disabled:text-disabled'
