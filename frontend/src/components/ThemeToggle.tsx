import type { Theme } from '../hooks/useTheme'
import { Switch } from './Switch'

interface Props {
  theme: Theme
  onToggle: () => void
}

export function ThemeToggle({ theme, onToggle }: Props) {
  const isLight = theme === 'light'
  return (
    <div className="flex items-center gap-2 px-1">
      <span className="text-[13px] text-secondary" aria-hidden="true">☾</span>
      <Switch on={isLight} onToggle={onToggle} label={`Switch to ${isLight ? 'dark' : 'light'} mode`} />
      <span className="text-[13px] text-secondary" aria-hidden="true">☀</span>
    </div>
  )
}
