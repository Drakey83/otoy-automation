import { apiPostOk } from '../api'
import { Modal } from './Modal'
import { BTN, SECTION_LABEL } from '../ui'

interface PhaseSummary {
  succeeded: number
  failed: number
  total: number
}

interface Props {
  open: boolean
  succeeded: number
  failed: number
  total: number
  remaining: number
  isEditRound?: boolean
  // When present, the pop-up summarizes BOTH phases: this is Phase 1 (the main
  // run), and the succeeded/failed/total props above are Phase 2 (the edit
  // verification round). Only set when an edit round actually ran.
  mainRun?: PhaseSummary
  /** What became of the screen recordings, straight from the run log. */
  videos?: { kept: number; deleted: number }
  onClose: () => void
}

/** WHAT HAPPENED TO THE FOOTAGE, said out loud for the first time.
 *
 *  Every run is screen-recorded so a failure can be watched back instead of guessed at from an
 *  error message, and the recording is deleted when nothing failed, because then there is
 *  nothing to debug. Both halves are right and both were completely silent — so the recordings
 *  existed only for somebody who already knew to go looking, which is nobody on the night it
 *  would have helped.
 *
 *  A BUTTON, NOT A PATH. Printing the folder's location would leave the reader retyping it. The
 *  button asks the server to open that one folder — the path is not sent from here, so this
 *  cannot become "open anything". */
function Recordings({ videos }: { videos?: { kept: number; deleted: number } }) {
  if (!videos || (!videos.kept && !videos.deleted)) return null
  const kept = videos.kept > 0
  return (
    <div className="flex items-center justify-center gap-2 text-ui-xs text-muted">
      <span>
        {kept
          ? `${videos.kept} screen recording${videos.kept !== 1 ? 's' : ''} kept, so you can watch back what failed`
          : `Screen recording deleted — nothing failed, so there is nothing to watch back`}
      </span>
      {kept && (
        <button
          type="button"
          className="rounded-tight border border-line-strong px-1.5 py-hair text-ui-2xs font-bold text-secondary transition-colors duration-150 hover:border-line-accent hover:text-primary"
          onClick={() => { void apiPostOk('/api/open-recordings-folder') }}
        >Open folder</button>
      )}
    </div>
  )
}

/** Small labeled stat card for one phase's Succeeded/Failed tally. */
function PhaseBlock({ label, succeeded, failed }: { label: string; succeeded: number; failed: number }) {
  return (
    <div className="rounded-panel border border-line-strong bg-card px-3 py-2.5">
      <div className={`mb-1.5 text-center ${SECTION_LABEL}`}>{label}</div>
      <div className="grid grid-cols-2 gap-2">
        <div className="text-center">
          <div className="font-mono text-ui-display font-bold text-ok">{succeeded}</div>
          <div className={SECTION_LABEL}>Succeeded</div>
        </div>
        <div className="text-center">
          <div className={`font-mono text-ui-display font-bold ${failed > 0 ? 'text-err' : 'text-muted'}`}>{failed}</div>
          <div className={SECTION_LABEL}>Failed</div>
        </div>
      </div>
    </div>
  )
}

/** Exact 3-way copy from the real dashboard.html showRunCompleteModal(), plus:
 *  (1) an edit-round variant of each headline/sub, and (2) a DUAL-PHASE variant
 *  (when `mainRun` is set) that reports how BOTH the main run and the edit
 *  verification round went, rather than only the edit round. */
export function RunCompleteModal({ open, succeeded, failed, total, remaining, isEditRound, mainRun, videos, onClose }: Props) {
  // ── DUAL-PHASE: an edit round ran, so report Phase 1 AND Phase 2 together ──
  if (mainRun) {
    const bothPerfect = remaining === 0 && failed === 0 && mainRun.failed === 0
    let emoji: string, headline: string, sub: string
    if (remaining > 0) {
      emoji = '⏹️'
      headline = 'Stopped Early'
      sub = `The edit round stopped before finishing — ${remaining} model${remaining !== 1 ? 's' : ''} skipped. Here's how both phases went:`
    } else if (bothPerfect) {
      emoji = '🎉🏆🎉'
      headline = 'Perfect Run!'
      sub = `The main run and all ${total} edit-test rerun${total !== 1 ? 's' : ''} finished without a single failure!`
    } else {
      emoji = '🎬'
      headline = 'Run + Edit Test Complete'
      sub = 'Both phases finished processing — full results below.'
    }
    return (
      <Modal
        open={open}
        onClose={onClose}
        icon={emoji}
        title={headline}
        actions={
          <button type="button" onClick={onClose} className={`w-full ${BTN.sidebar}`}>Close</button>
        }
      >
        <div className="text-center text-ui-sm text-muted">{sub}</div>
        <div className="grid gap-2">
          <PhaseBlock label="Main Run · Phase 1" succeeded={mainRun.succeeded} failed={mainRun.failed} />
          <PhaseBlock label="Edit Verification · Phase 2" succeeded={succeeded} failed={failed} />
        </div>
        <Recordings videos={videos} />
      </Modal>
    )
  }

  // ── SINGLE-PHASE: original behavior (no edit round ran) ────────────────────
  let emoji: string, headline: string, sub: string, showFailStat: boolean
  if (remaining > 0) {
    emoji = '⏹️'; headline = isEditRound ? 'Edit Test Stopped Early' : 'Run Stopped Early'
    sub = `Stopped before finishing — ${remaining} model${remaining !== 1 ? 's' : ''} skipped.`
    showFailStat = failed > 0
  } else if (failed === 0) {
    emoji = '🎉🏆🎉'; headline = isEditRound ? 'Perfect Edit Test!' : 'Perfect Run!'
    sub = isEditRound
      ? `All ${total} edit-test rerun${total !== 1 ? 's' : ''} generated without a single failure!`
      : `All ${total} model${total !== 1 ? 's' : ''} generated without a single failure!`
    showFailStat = false
  } else {
    emoji = '🎬'; headline = isEditRound ? 'Edit Test Complete' : 'Run Complete'
    sub = isEditRound ? 'Your edit-test rerun finished processing.' : 'Your queue finished processing.'
    showFailStat = true
  }

  return (
    <Modal
      open={open}
      onClose={onClose}
      icon={emoji}
      title={headline}
      actions={
        <button type="button" onClick={onClose} className={`w-full ${BTN.sidebar}`}>Close</button>
      }
    >
      <div className="text-center text-ui-sm text-muted">{sub}</div>
      <div className={`grid gap-2 ${showFailStat ? 'grid-cols-2' : 'grid-cols-1'}`}>
        <div className="rounded-panel border border-line-strong bg-card px-3 py-2.5 text-center">
          <div className="font-mono text-ui-display font-bold text-ok">{succeeded}</div>
          <div className={SECTION_LABEL}>Succeeded</div>
        </div>
        {showFailStat && (
          <div className="rounded-panel border border-line-strong bg-card px-3 py-2.5 text-center">
            <div className="font-mono text-ui-display font-bold text-err">{failed}</div>
            <div className={SECTION_LABEL}>Failed</div>
          </div>
        )}
      </div>
      <Recordings videos={videos} />
    </Modal>
  )
}
