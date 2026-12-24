import { useEffect, useId, useRef, type ReactNode } from 'react'
import { isTopLayer, useEscapeToClose } from '../hooks/useEscapeToClose'
import { createPortal } from 'react-dom'

interface Props {
  open: boolean
  onClose: () => void
  icon?: string
  title: string
  children?: ReactNode
  actions?: ReactNode
  /** Border/glow tint — 'danger' for destructive confirmations. */
  tone?: 'default' | 'danger'
  width?: number
  closeOnBackdrop?: boolean
}

const TONE_BORDER = {
  default: 'border-line-accent',
  danger:  'border-err/40',
} as const

// Combined into one shadow-[...] utility per tone (panel elevation + tone
// glow as two layers of a single box-shadow) — two separate shadow-*
// classes would fight over the same CSS property instead of layering.
const TONE_SHADOW = {
  default: 'shadow-[var(--shadow-panel),var(--shadow-glow)]',
  // --color-err, not the dark theme's spelling of it. Written longhand this glow stayed the
  // dark red in light mode, where the token is a deeper one.
  danger:  'shadow-[var(--shadow-panel),var(--shadow-danger-glow)]',
} as const

/** Shared overlay + card shell for every modal in the app — icon, title,
 *  custom body content, and an actions row. Keeps 6+ modals from each
 *  reimplementing the same fixed-overlay/glass-panel/animation boilerplate. */
/** How many dialogs are open right now. See the inert effect below for why this is a count
 *  rather than a boolean, and why it lives here rather than in the component. */
let openDialogs = 0
export function Modal({
  open, onClose, icon, title, children, actions,
  tone = 'default', width = 320, closeOnBackdrop = true,
}: Props) {
  const panel = useRef<HTMLDivElement>(null)
  const titleId = useId()

  // THE OUTERMOST LAYER. Whatever is open inside this dialog — a date picker, a time picker, a
  // half-typed value in one of them — gets Escape before the dialog does. This used to be a
  // branch in the capture-phase listener below, which meant the dialog always won and the two
  // pickers' own Escape handling had never run in the life of the project.
  // The panel is handed over too, so the same stack can answer "who owns Tab right now" — see
  // isTopLayer. Escape and Tab were the same bug; they are now the same rule.
  useEscapeToClose(open, onClose, () => panel.current)
  /** THE PAGE BEHIND A DIALOG IS OUT OF SERVICE, and until now only the Tab key knew it.
   *
   *  The trap below stops Tab walking out of the panel, which is most of the problem and was
   *  worth doing. It is not all of it: `inert` and `aria-disabled` appeared ZERO times in the
   *  whole interface, so everything under the overlay stayed in the accessibility tree and
   *  stayed clickable. A screen reader could browse the covered page freely; a stray pointer
   *  event could reach a control nobody can see. Neither is caught by a focus trap, because
   *  neither goes through focus.
   *
   *  ONE ATTRIBUTE ON ONE ELEMENT. The dialog portals to document.body, so #root is exactly
   *  everything that is NOT the dialog - no marking children, no list to keep in step.
   *  `inert` removes it from the tab order, from hit-testing and from the accessibility tree
   *  in one go, which is the whole reason to prefer it to aria-hidden.
   *
   *  COUNTED, NOT SET AND CLEARED. Two dialogs can be open at once - the schedule form opens
   *  the delete confirmation over itself - and a plain boolean would have the inner one
   *  restore the page while the outer one is still up. The count is module-level for the same
   *  reason the Escape stack is: it is a property of the app, not of any one dialog.
   */
  useEffect(() => {
    if (!open) return
    const root = document.getElementById('root')
    openDialogs += 1
    if (root) root.inert = true
    return () => {
      openDialogs -= 1
      if (root && openDialogs === 0) root.inert = false
    }
  }, [open])

  /** EVERYTHING A DIALOG OWES A KEYBOARD, in one place.
   *
   *  Fourteen files use this component, and none of them had any of this: no Escape, no focus
   *  trap, no roles, no focus restore. An independent review scored the app's controls 58/100
   *  and this was most of it. Fixing it here fixes all fourteen at once, which is the whole
   *  argument for the component existing — and the reason it must not quietly regress here.
   *
   *  Deliberately one effect rather than four. All of it is the same lifetime — it starts when
   *  the dialog opens and ends when it closes — and splitting it would mean four cleanups that
   *  have to agree about ordering. The focus restore in particular must run AFTER the listener
   *  is removed, which a single cleanup gets right by construction.
   *
   *  Hooks sit above the `open` early-return, not below it: React requires the same hooks on
   *  every render, and an early return between them is the classic way to break that. */
  useEffect(() => {
    if (!open) return
    // Where the keyboard was before this opened, so it can be put back. Without this, closing a
    // dialog drops focus at the top of the document and the next Tab starts from the beginning.
    const returnTo = document.activeElement as HTMLElement | null

    const focusable = () => Array.from(
      panel.current?.querySelectorAll<HTMLElement>(
        'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])') ?? [],
    ).filter(el => !el.hasAttribute('disabled') && el.offsetParent !== null)

    // Focus the first real control if there is one, else the panel itself — so a dialog that is
    // only a message still takes the keyboard rather than leaving it behind on the page.
    const first = focusable()[0]
    ;(first ?? panel.current)?.focus()

    const onKey = (e: KeyboardEvent) => {
      // ESCAPE IS NOT HANDLED HERE ANY MORE — see useEscapeToClose. It used to be, in this same
      // capture-phase listener, which meant a dialog closed itself before a picker open INSIDE
      // it could see the key. Both pickers had already written the right behaviour and neither
      // had ever run. Ordering by nesting lives in the hook; this listener keeps the Tab trap,
      // which genuinely is the dialog's own business.
      if (e.key !== 'Tab') return
      // SOMETHING IS OPEN ON TOP OF THIS DIALOG — a date or time picker — so Tab is its business,
      // not ours. Those pickers render through a portal, attached to the document rather than to
      // this panel, so the containment test below reads focus moving INTO one as focus escaping
      // and hauls it back. Measured before this line existed: opening a schedule's date picker
      // and pressing Tab took focus to the time field, then the repeat buttons, then onward, and
      // never once into the calendar sitting open on the screen.
      if (!isTopLayer(panel.current)) return
      // THE TRAP. Without it, Tab walks straight out of the dialog and into the page behind it,
      // which is still visually covered — so the focus ring disappears and the keyboard is lost
      // somewhere under the overlay.
      const items = focusable()
      if (items.length === 0) {
        e.preventDefault()
        return
      }
      const edge = e.shiftKey ? items[0] : items[items.length - 1]
      if (document.activeElement === edge || !panel.current?.contains(document.activeElement)) {
        e.preventDefault()
        ;(e.shiftKey ? items[items.length - 1] : items[0]).focus()
      }
    }
    document.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('keydown', onKey, true)
      returnTo?.focus?.()
    }
    // `[open]` ONLY, and the omission of `onClose` is the fix rather than an oversight.
    //
    // Eighteen of the nineteen call sites pass an inline arrow — `onClose={() => setThing(null)}`
    // — so `onClose` has a brand-new identity on every render of the parent. Listing it here
    // meant this effect tore down and re-ran on every one of those renders, and the app renders
    // its parents constantly: the schedules poll alone lands every ten seconds and always hands
    // React a fresh array.
    //
    // Each of those re-runs fired the cleanup (`returnTo?.focus?.()`, throwing focus OUT of the
    // open dialog) and then the body (`first.focus()`, yanking it to the first control). So
    // typing a schedule name lost its place on a timer, and `returnTo` was re-captured from
    // INSIDE the dialog each time, which quietly destroyed focus restore as well.
    //
    // The effect never reads `onClose` — Escape moved to useEscapeToClose — so there is nothing
    // to go stale. useEscapeToClose keeps `close` in a ref for exactly this reason; this is the
    // same problem, one file over, and it was left in place when Escape moved out.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  if (!open) return null

  // Portal to <body> so the fixed-overlay centers on the REAL viewport. Without
  // this, a modal rendered inside a panel that establishes a containing block
  // for fixed elements (the Aero-Glass sidebar's transform/filter) gets trapped
  // inside that panel's box instead of the screen — e.g. the Edit-Verification
  // warning was stuck in the sidebar's width. Every modal now centers correctly
  // regardless of where in the tree it's rendered.
  return createPortal(
    // Overlay backdrop-blur — frosts the whole page behind the dialog
    // (single fullscreen element, no transform: nothing like the blurred-
    // grid-cards compositor bug). Panel gets a specular top shine, the same
    // "light from above" treatment as the queue cards, rounded-tight to sit just
    // inside the panel's own radius — NOT overflow-hidden on the panel,
    // which would clip InfoTip bubbles inside modal content.
    // A NAME THAT IS NOT A STYLE. Five test sites located this overlay by its z-index class,
    // so putting the stacking order onto a named scale broke all five - they were pinned to a
    // number that was always a styling detail. data-dialog-overlay exists in order to be found,
    // so changing how the dialog looks can no longer change how it is located.
    <div
      onClick={closeOnBackdrop ? onClose : undefined}
      data-dialog-overlay=""
      className="fixed inset-0 z-[var(--z-dialog)] flex items-center justify-center bg-overlay backdrop-blur-[5px] [animation:fadeIn_0.18s_var(--ease-smooth)]"
    >
      <div
        ref={panel}
        // A dialog has to SAY it is one, or a screen reader announces a div and keeps reading
        // the page behind it as though it were still available. aria-labelledby points at the
        // title below so it is announced by name rather than as a bare "dialog".
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        // -1 so the panel can hold focus for a message-only dialog with no controls in it,
        // without inserting itself into the ordinary Tab order.
        tabIndex={-1}
        onClick={e => e.stopPropagation()}
        className={`relative flex max-h-[calc(100vh-2rem)] max-w-[calc(100vw-2rem)] flex-col gap-4 rounded-card border bg-panel p-6 outline-none backdrop-blur-xl backdrop-saturate-150 [animation:slideUp_0.28s_var(--ease-spring)] ${TONE_BORDER[tone]} ${TONE_SHADOW[tone]}`}
        // `width` stays the DESIRED width and the max-width above is the cap, so the widest
        // dialog here — the schedule calendar at 620px — stops overhanging a narrow window
        // instead of being clipped 60px each side at the 500px minimum the shell permits.
        style={{ width }}
      >
        <div className="pointer-events-none absolute inset-x-0 top-0 h-[46px] rounded-t-card bg-gradient-to-b from-white/12 to-transparent" />
        <div className="text-center">
          {/* aria-hidden: the icon is decoration, and a screen reader spelling out an emoji
              before the title is noise, not information. */}
          {icon && <div aria-hidden="true" className="animate-pop mb-1.5 text-[28px]">{icon}</div>}
          <div id={titleId} className="text-ui-lg font-bold text-primary">{title}</div>
        </div>
        {/* THE BODY SCROLLS; THE TITLE AND THE BUTTONS DO NOT.
            Before this, nothing here had a maximum height and the overlay did not scroll, so a
            dialog taller than the window was centred and therefore clipped EQUALLY AT BOTH ENDS
            with no way to reach either. That is not a corner case: the shell resizes itself to
            half the monitor on every launch, so a 1080p laptop at 150% scaling gets a ~681px
            viewport, and the schedule calendar is about 790px of content — losing its month
            navigation off the top, its agenda off the bottom, and it carries no Close button at
            all, so the only ways out are Escape or a backdrop click on the strip still visible.
            The schedule form with a custom model list is ~970px and clips at 125% too.

            Scrolling the BODY rather than the whole panel keeps the title and the actions on
            screen — losing sight of Save while scrolling a long form is its own small trap. */}
        {/* THE TIGHTENING BELONGS TO THIS BOX, NOT TO WHAT IS INSIDE IT.
            Reported as "clipped text in pop up", with the first line of a dialog's message
            sliced through the middle.

            Every dialog opened its message with a `-mt-2` — twelve of them, in ten files, all
            doing the same thing: closing the 16px gap this panel puts under the title. On the
            FIRST child of a scrolling box that does not tighten anything, it moves the content
            above the scroll origin, and a scroll box cannot be scrolled to a negative offset.
            So the top eight pixels were not merely hidden, they were unreachable, in every
            dialog in the app.

            A negative margin on the BOX moves its clipping edge with it, so the same eight
            pixels of tightening costs nothing. One place, every dialog, and nothing for the next
            one to remember. */}
        {/* overflow-x-hidden, and it is not belt-and-braces.
            Setting overflow-y to auto makes the OTHER axis auto too, so anything wider than
            this box gets a horizontal scrollbar — and a dialog with a full-bleed divider in it
            always has something wider. The Scheduled Runs calendar has one: `hr-shadow-line
            -mx-6`, a rule deliberately pulled 24px past the padding on each side so it spans
            the dialog edge to edge. That is the design; the scrollbar was the accident.
            Reported as "why is this scroll bar there, there is no reason for one and it just
            makes it look sloppy" — correct on both counts. Clipping the bleed keeps the rule
            looking right and takes the bar away; removing the negative margin would have taken
            the bar away by breaking the rule. */}
        {/* THE BODY OWNS THE SPACE BETWEEN ITS CHILDREN, and that is the fix for a
            complaint made three times: "its like you made the font larger but never came back
            and made the spacing and UI flow with it", then "it still looks aweful", then with a
            picture — "notice how there is no padding above 'Scheduled Runs' text but there is a
            tone of space below it".

            It was a block container, so every child spaced ITSELF with its own bottom margin and
            nothing had space above it. A field label carries `mb-1` and no top margin, so at the
            larger type each heading sat ON the control above it: DATE touching the name box,
            REPEAT touching the row above, and a divider with the next heading flush against it.
            Fixing them one at a time would be twenty edits and the twenty-first would be missed.

            One gap here spaces every child of every dialog the same, and each field keeps its own
            small label-to-control gap inside itself — so the rhythm reads as heading, its
            control, space, next heading. Nothing in a dialog needs its own top margin any more.

            ROOMY, from the named ladder: "panel headers, and rows that carry a heading". Tried
            at cozy first and looked at: 7px between groups against the 4px a label already has
            under it is not enough of a difference for the eye to group them — a label needs to
            be clearly closer to its own control than to the field above. 9 against 4 reads. */}
        <div data-dialog-scroll
             className="-mt-2 flex min-h-0 flex-1 flex-col gap-roomy overflow-y-auto overflow-x-hidden">
          {children}
        </div>
        {actions}
      </div>
    </div>,
    document.body,
  )
}
