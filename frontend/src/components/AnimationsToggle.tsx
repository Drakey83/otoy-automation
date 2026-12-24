import { Switch } from './Switch'

interface Props {
  enabled: boolean
  onToggle: () => void
}

/** Header toggle to turn UI animations + the blurred background effects on/off —
 *  a per-device performance option for less capable computers. The ✨ hints
 *  "effects"; the tooltip spells it out. */
export function AnimationsToggle({ enabled, onToggle }: Props) {
  return (
    <div className="flex items-center gap-2 px-1">
      <span className="text-[12px] text-secondary" aria-hidden="true">✨</span>
      <Switch
        on={enabled}
        onToggle={onToggle}
        label="Toggle animations"
        tip={enabled
          ? 'Animations ON — turn OFF for smoother performance on less powerful computers'
          : 'Animations OFF — turn ON for the full visual effects'}
      />
    </div>
  )
}
