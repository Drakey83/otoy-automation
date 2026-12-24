import { useState } from 'react'
import { useEnvironments } from '../hooks/useEnvironments'
import { EnvironmentButton } from './EnvironmentButton'
import { EnvironmentEditPanel } from './EnvironmentEditPanel'
import { EnvironmentSwitchConfirmModal } from './EnvironmentSwitchConfirmModal'
import { Modal } from './Modal'
import { BTN } from '../ui'

interface Props {
  /** Disable switching/editing while any run/discovery/sync is active — a
   *  mid-flight switch could point an in-progress job at the wrong
   *  environment or corrupt in-flight state. */
  disabled: boolean
  /** Fires after a successful switch so the caller can refetch models —
   *  the reconcile scan's own result still surfaces via the existing
   *  DiscoveryResultModal (this is just for the immediate model-list swap). */
  onSwitched?: () => void
  /** Fires whenever an Edit URL panel opens/closes, so the parent sidebar
   *  can collapse its other sections to make room — with all three
   *  environment rows plus the panel, there isn't space for everything
   *  above it to stay expanded too without scrolling (which the user
   *  explicitly doesn't want; they want the buttons to stay visible,
   *  shifting to make room, not scrolled out of view). */
  onEditingChange?: (isEditing: boolean) => void
}

// Lives in Dashboard's sidebar (2026-07-10 — moved out of the header entirely;
// Catalog has no persistent sidebar, so environment-switching is Dashboard-
// only by explicit user choice). ALWAYS shows all three (2026-07-10 — the
// earlier collapse-to-active-only/click-to-reveal version was replaced per
// user request: "I want all of the buttons viewable at all times" — instead
// of hiding the inactive two, EnvironmentButton itself renders the ACTIVE one
// larger/more prominent and the inactive two as compact rows, so all three
// stay visible and clickable without needing extra vertical space.
export function EnvironmentSelector({ disabled, onSwitched, onEditingChange }: Props) {
  const { environments, active, order, hasCredentials, switchEnvironment, setEnvironmentUrl, saveCredentials } = useEnvironments()
  const [pendingSwitch, setPendingSwitch] = useState<string | null>(null)
  // Which single environment's Edit URL panel is open — owned HERE (not by
  // EnvironmentButton) so the panel can render INLINE right after its own
  // button, in normal document flow, pushing the buttons below it down
  // instead of floating on top of them (2026-07-10 redesign, replacing the
  // portaled/fixed-position popover per user request).
  const [editingKey, setEditingKey] = useState<string | null>(null)
  /** Why the last switch was refused, or null.
   *
   *  Declared up here with the other hooks and NOT beside the handler that sets it: there is
   *  an early `return null` below for the pre-load state, and a useState after it would run
   *  conditionally — React's one hard rule, and a bug that shows up as scrambled state rather
   *  than as an error. */
  const [switchRefused, setSwitchRefused] = useState<string | null>(null)

  const updateEditingKey = (next: string | null) => {
    setEditingKey(next)
    onEditingChange?.(next !== null)
  }

  if (!environments) return null

  const handleConfirm = async () => {
    const target = pendingSwitch
    setPendingSwitch(null)
    if (!target) return
    // THE RESULT DECIDES WHETHER ANYTHING HAPPENED.
    //
    // onSwitched clears the run log — that is the point of it, since results from one
    // environment must not be shown under another. It was called unconditionally, including
    // when the server had REFUSED the switch: press the button while something else holds
    // the browser and the environment stays exactly where it was while your run results are
    // wiped. Nothing said no; the log just emptied.
    //
    // The endpoint answers HTTP 200 with {started:false, reason} when it refuses, and it
    // refuses more often now that it also declines during a run's confirmation drain and
    // while a scheduled run holds the machine — so reading the body is not optional.
    const res = await switchEnvironment(target)
    if (!res?.started) {
      setSwitchRefused(res?.reason || res?.error
                       || 'The environment could not be switched just now.')
      return
    }
    onSwitched?.()
  }

  return (
    <>
      <div className="flex flex-col gap-1.5">
        {order.map(key => (
          <div key={key}>
            <EnvironmentButton
              label={environments[key].label}
              isActive={active === key}
              disabled={disabled}
              isEditing={editingKey === key}
              onSelect={() => { if (active !== key) setPendingSwitch(key) }}
              onToggleEdit={() => updateEditingKey(editingKey === key ? null : key)}
            />
            {editingKey === key && (
              <EnvironmentEditPanel
                url={environments[key].base_url}
                // Only dev sits behind HTTP Basic Auth — betaprod/prod pass
                // false, so the login fields appear on the Dev panel alone.
                needsBasicAuth={!!environments[key].needs_basic_auth}
                hasCredentials={hasCredentials}
                onSaveUrl={(url) => setEnvironmentUrl(key, url)}
                onSaveCredentials={saveCredentials}
                // A run or a scan is using this environment: the address is frozen, the login
                // is not. Opening this panel mid-run is the point — it is where a refused
                // password gets replaced without stopping the run.
                busy={disabled}
                onClose={() => updateEditingKey(null)}
              />
            )}
          </div>
        ))}
      </div>
      <EnvironmentSwitchConfirmModal
        open={pendingSwitch !== null}
        targetLabel={pendingSwitch ? environments[pendingSwitch].label : ''}
        // Only warn when the target catalog is KNOWN-empty (=== false); undefined
        // (older backend) never triggers a false "this is slow" note.
        firstSwitch={pendingSwitch ? environments[pendingSwitch].populated === false : false}
        onClose={() => setPendingSwitch(null)}
        onConfirm={handleConfirm}
      />
      {switchRefused && (
        // A refusal has to be VISIBLE. Silently doing nothing after a confirmed action reads
        // as the button being broken — and the previous behaviour was worse than nothing,
        // because it also emptied the run log on the way past.
        <Modal
          open
          onClose={() => setSwitchRefused(null)}
          icon="⏳"
          title="Environment not switched"
          width={380}
          actions={
            <button
              type="button"
              onClick={() => setSwitchRefused(null)}
              className={`w-full ${BTN.sidebar}`}
            >Got it</button>
          }
        >
          <div className="text-ui-sm leading-relaxed text-secondary">
            The environment stayed where it was because <b className="text-primary">{switchRefused}</b>.
          </div>
          <div className="text-ui-sm leading-relaxed text-secondary">
            Your run results have been left alone. Try again once it has finished.
          </div>
        </Modal>
      )}
    </>
  )
}
