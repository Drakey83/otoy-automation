import { InfoTip } from './InfoTip'
import { SECTION_LABEL } from '../ui'
import type { ModelRunStatus } from '../types'
import { STATUS_ORDER } from '../utils/statusMeta'

interface Props {
  editVerificationEnabled: boolean
  /** Render as a single row of swatches instead of a stacked list (~110px
   *  shorter). Used when the sidebar is short on room.
   *
   *  Deliberately a COMPACT form rather than hiding the section: an earlier
   *  version dropped the Status Key entirely on shorter windows, which removed
   *  the only explanation of the card colours with no way to bring it back. Every
   *  status keeps its swatch and its hover explanation here — the labels move into
   *  the tooltip, nothing becomes unreachable. */
  compact?: boolean
}

const SWATCH_CLASS: Record<ModelRunStatus, string> = {
  // Matches each QueueCard status badge's own fill exactly (see
  // BADGE_CLASS in QueueCard.tsx) — waiting has no strong color identity by
  // design, so it gets a bordered neutral dot instead of a solid fill.
  waiting:         'bg-secondary/14 border border-line-strong',
  running:         'bg-accent',
  success_pending: 'bg-pending',
  success:         'bg-ok',
  failed:          'bg-err',
}

// Edit-test round's own success colors (see EDIT_BADGE_CLASS in QueueCard.tsx
// / --color-edit-ok/--color-edit-pending in index.css) — shown instead of
// SWATCH_CLASS while viewingEditResults is true.
const EDIT_SWATCH_CLASS: Partial<Record<ModelRunStatus, string>> = {
  success_pending: 'bg-edit-pending',
  success:         'bg-edit-ok',
}

// SHORT LABELS, because the key is now two columns.
//
// The sidebar is 228px wide with 14px of padding, so a column is about 97px — of which the
// swatch, the info icon and their gaps take roughly 28. "Confirmed (2 of 2)" does not fit in
// what is left and would either wrap to two lines or push the info icon out of the column,
// which is what the single-column list was avoiding by being tall.
//
// THE FRACTION CAME OFF WHEN THE TYPE SCALE STEPPED UP. "Confirmed 2/2" fitted at 9px type and
// stopped fitting at 10px — thirteen characters where twelve now go. The fraction was the part
// to lose: the two stages are already named ("Started" then "Confirmed"), the swatches already
// differ, and the sentence that explains what the two stages ARE is one hover away and always
// was. The number was restating the word beside it.
//
// The card keeps its full "Confirmed (2 of 2)" — it has the room, and it is the surface where
// the count is doing real work.
const LABEL: Record<ModelRunStatus, string> = {
  waiting:         'Queued',
  running:         'Generating',
  success_pending: 'Started',
  success:         'Confirmed',
  failed:          'Failed',
}

// Same colors, different wording — shown instead of LABEL/TIP while
// viewingEditResults is true, so the legend is explicit that the two-part
// success states on screen right now describe the edit-test round, not the
// original run (Queued/Generating/Failed read fine unchanged either way).
const EDIT_LABEL: Partial<Record<ModelRunStatus, string>> = {
  success_pending: 'Started',
  success:         'Confirmed',
}

const TIP: Record<ModelRunStatus, string> = {
  waiting:         'Not started yet.',
  running:         'Actively submitting/generating right now.',
  success_pending: 'The site confirmed generation started — not yet confirmed it actually finished. A background check revisits this in the next couple of minutes.',
  success:         'Confirmed complete — verified against the site’s own history, not just the initial "started" signal.',
  failed:          'Confirmed failed, either immediately or after a later check found the job was rejected server-side. Hover the card for the full error.',
}

const EDIT_TIP: Partial<Record<ModelRunStatus, string>> = {
  success_pending: 'The site confirmed the edit-test resubmission started — not yet confirmed it actually finished. A background check revisits this in the next couple of minutes.',
  success:         'Confirmed complete — the edit-test rerun was verified against the site’s own history, not just the initial "started" signal.',
}

// The two-part success states are the only ones the edit round adds its own
// (blue) colors + wording for — Queued/Generating/Failed read the same either way.
const EDIT_STATES: ModelRunStatus[] = ['success_pending', 'success']

/** Colours that appear on the cards without being a status of their own.
 *
 *  A key that omits a colour you can see on screen is worse than no key — which is how the
 *  amber retry came to be listed here after being asked about more than once, and why the tan
 *  warning is listed now that it exists. */
const EXTRAS: { key: string; swatch: string; label: string; tip: string }[] = [
  {
    key: 'retrying',
    swatch: 'bg-warn',
    label: 'Retrying',
    tip: "Amber, with a ↻ and 'Slight hiccup — retrying'. The site returned a temporary error — high demand, a service blip, 'something went wrong' — so this is NOT counted as a failure and the run is already having another go. Hover the card's caption to read the exact error. If it runs out of attempts it turns red and becomes a real failure.",
  },
  {
    key: 'no_thumbnail',
    swatch: 'bg-unpublished',
    label: 'No thumbnail',
    tip: 'Tan. The generation succeeded — the site accepted it and reported it finished — but no thumbnail came back for it, and in some cases the site has no record of the generation at all. There MIGHT be something wrong with the site\'s generation, which is why it stays a success rather than being called an error: some 3D results legitimately have no render. Audio is never marked this way, having no thumbnail by nature. Also written into the run log.',
  },
]

/** One cell of the key: swatch, short label, and the full explanation on its info icon.
 *
 *  THE BUBBLE IS ANCHORED TO THE ROW, NOT TO THE ICON — and it has to be, now that there are
 *  two columns.
 *
 *  .info-tip::after is 170px wide with `right: 0`, so it hangs off its anchor's right edge and
 *  grows LEFTWARD. In a single-column list every icon sat at the sidebar's right edge, so that
 *  was always safe. In two columns the LEFT column's icon sits near the middle, and 170px of
 *  leftward bubble from there runs straight off the sidebar — and off the window, because the
 *  sidebar is the leftmost thing on screen. It cannot even scroll into view: the sidebar's
 *  overflow-y-auto forces overflow-x to compute as auto too, so the bubble is simply clipped.
 *  Reported immediately, and visible in the screenshot: half of "Started 1/2"'s explanation
 *  cut off at the edge of the app.
 *
 *  The codebase already had the fix for exactly this, used by the Slack and tray rows where a
 *  control holds the right edge: `position: static` on the icon makes its bubble resolve
 *  `right: 0` against the nearest POSITIONED ancestor instead — so it lines up on that
 *  ancestor's right edge and grows leftward across its full width, which is where the room is.
 *
 *  The anchor is the ROW, not the whole grid. Anchoring to the grid also fixes the clipping,
 *  but `bottom: calc(100% + 7px)` is measured from the anchor too — so every bubble, including
 *  the bottom row's, would appear above the entire block, floating away from the thing being
 *  hovered. Pairs are therefore rendered as real rows rather than as one CSS grid: same two
 *  columns on screen, but each row is its own positioned anchor, so the bubble sits directly
 *  above the row it belongs to and still spans the sidebar's width. */
function LegendItem({ swatch, label, tip }: { swatch: string; label: string; tip: string }) {
  return (
    <div className="flex min-w-0 flex-1 items-center gap-1.5">
      <span className={`h-2 w-2 flex-shrink-0 rounded-full ${swatch}`} />
      <span className="truncate text-ui-2xs text-secondary">{label}</span>
      <InfoTip tip={tip} className="info-tip--anchor-row ml-auto flex-shrink-0" />
    </div>
  )
}

type Entry = { key: string; swatch: string; label: string; tip: string }

/** Two entries per row — the row being the tooltip's anchor. An odd final entry keeps its
 *  half-width by pairing with an empty cell, so the columns stay aligned. */
function LegendRows({ entries }: { entries: Entry[] }) {
  const rows: Entry[][] = []
  for (let i = 0; i < entries.length; i += 2) rows.push(entries.slice(i, i + 2))
  return (
    <div className="flex flex-col gap-1">
      {rows.map(row => (
        <div key={row[0].key} className="tip-row flex items-center gap-2">
          {row.map(e => (
            <LegendItem key={e.key} swatch={e.swatch} label={e.label} tip={e.tip} />
          ))}
          {row.length === 1 && <span className="flex-1" />}
        </div>
      ))}
    </div>
  )
}

export function StatusLegend({ editVerificationEnabled, compact = false }: Props) {
  if (compact) {
    // One row: label + a swatch per status, each swatch carrying its own name and
    // explanation on hover. Same information, ~110px less height, still complete.
    const states: ModelRunStatus[] = [...STATUS_ORDER]
    return (
      <div className="flex items-center gap-1.5">
        <span className={SECTION_LABEL}>Status</span>
        {/* flex-wrap: Edit Verification appends its two-part swatches to this row, and at
            228px the grown row ran off the sidebar's right edge — a dot half-clipped is
            exactly what the owner circled (1080p, 2026-08-22). Wrapping costs one extra
            14px line only in that state; clipping costs a status colour its existence. */}
        <div className="flex min-w-0 flex-1 flex-wrap items-center justify-end gap-cozy">
          {states.map(status => (
            <span
              key={status}
              // THE ONLY EXPLANATION OF THE CARD COLOURS, and when the sidebar is short this row
              // collapses to exactly these dots — so without a mouse there was no way to find out
              // what red, amber, blue or grey mean, on the screen whose whole job is reporting
              // status. Nothing inside a dot can take focus, so the dot itself has to.
              tabIndex={0}
              role="img"
              aria-label={`${LABEL[status]} — ${TIP[status]}`}
              className="legend-tip flex items-center"
              data-tip={`${LABEL[status]} — ${TIP[status]}`}
            >
              <span className={`h-roomy w-roomy flex-shrink-0 rounded-full ${SWATCH_CLASS[status]}`} />
            </span>
          ))}
          {/* The extras belong in the compact form too, for the same reason they belong in the
              full one: they are colours on screen. */}
          {EXTRAS.map(x => (
            <span key={x.key} tabIndex={0} role="img" aria-label={`${x.label} — ${x.tip}`}
                  className="legend-tip flex items-center" data-tip={`${x.label} — ${x.tip}`}>
              <span className={`h-roomy w-roomy flex-shrink-0 rounded-full ${x.swatch}`} />
            </span>
          ))}
          {editVerificationEnabled && (
            <>
              <span className="h-2.5 w-px bg-[color:var(--color-line-strong)]" />
              {EDIT_STATES.map(status => (
                <span
                  key={`edit-${status}`}
                  tabIndex={0}
                  role="img"
                  aria-label={`Edit ${EDIT_LABEL[status]} — ${EDIT_TIP[status]}`}
                  className="legend-tip flex items-center"
                  data-tip={`Edit ${EDIT_LABEL[status]} — ${EDIT_TIP[status]}`}
                >
                  <span className={`h-roomy w-roomy flex-shrink-0 rounded-full ${EDIT_SWATCH_CLASS[status]}`} />
                </span>
              ))}
            </>
          )}
        </div>
        <InfoTip tip="The colours used on the model cards and counters. Hover any dot for what it means. Shown compactly because the window is short on height — the full list returns when there's room." />
      </div>
    )
  }

  // TWO COLUMNS, so the whole key fits without collapsing — including the edit-verification
  // rows, which used to push it past the available height and trigger the compact form.
  // Seven entries plus two edit entries is nine rows stacked; paired up it is five.
  return (
    <div className="flex flex-col gap-2">
      <span className={SECTION_LABEL}>Status Key</span>
      <LegendRows
        entries={[
          ...STATUS_ORDER.map(status => ({
            key: status, swatch: SWATCH_CLASS[status], label: LABEL[status], tip: TIP[status],
          })),
          ...EXTRAS,
        ]}
      />
      {/* Edit-verification states — shown ONLY while the feature is ON, so the
          key explains the extra blue "Edit" colors that then appear on cards +
          in the top counters. Their own new (blue) swatch + plain-English tip. */}
      {/* No mt on top of the parent's gap, and a tighter pt: three separate spacings
          stacked below (gap + mt + pt) put ~18px between the last row and this label,
          which read as a hole inside one list. */}
      {editVerificationEnabled && (
        <div className="flex flex-col gap-1 border-t border-line pt-snug">
          <span className={SECTION_LABEL}>Edit Verification</span>
          <LegendRows
            entries={EDIT_STATES.map(status => ({
              key: `edit-${status}`,
              swatch: EDIT_SWATCH_CLASS[status]!,
              label: EDIT_LABEL[status]!,
              tip: EDIT_TIP[status]!,
            }))}
          />
        </div>
      )}
    </div>
  )
}
