import { SplitButton } from './SplitButton'

interface Props {
  checkedCount: number
  onSelectAll: () => void
  onClearSelection: () => void
  onDequeueAll: () => void
  onDeleteSelected: () => void
  discoveryRunning: boolean
  onUpdateNew: () => void
  onUpdateAll: () => void
  /** "Update All Models" (full wipe + re-scan) is Dev-only — hide it on
   *  Beta-Prod/Production instead of letting it fail after the confirm modal. */
  showUpdateAll: boolean
}

export function BatchActionsBar({
  checkedCount, onSelectAll, onClearSelection, onDequeueAll, onDeleteSelected,
  discoveryRunning, onUpdateNew, onUpdateAll, showUpdateAll,
}: Props) {
  return (
    <div className="tip-row flex flex-wrap items-center gap-2">
      {/* Both act on the models CURRENTLY SHOWN, which is the surprising part worth
          spelling out: with a type filter or a search active, "Select All" queues just
          those, not the whole catalogue. --below because this row sits near the top of
          the window. */}
      <button
        type="button"
        onClick={onSelectAll}
        data-tip="Adds every model currently listed to the run queue. If a type filter or search is active, only those are added — not the whole catalogue."
        className="hover-tip hover-tip--below rounded-control border border-line bg-card px-3 py-1.5 text-ui-xs font-semibold text-secondary transition-colors duration-150 hover:border-line-accent hover:bg-card-hover hover:text-primary"
      >Select All</button>
      <button
        type="button"
        onClick={onDequeueAll}
        data-tip="Empties the run queue — every model drops back into the catalogue. Doesn't delete anything."
        className="hover-tip hover-tip--below rounded-control border border-line bg-card px-3 py-1.5 text-ui-xs font-semibold text-secondary transition-colors duration-150 hover:border-line-accent hover:bg-card-hover hover:text-primary"
      >Dequeue All</button>
      {checkedCount > 0 && (
        <>
          <div className="h-4.5 w-px bg-line" />
          <button
            type="button"
            onClick={onClearSelection}
            data-tip="Unticks everything you've checked. The checked models scatter back through the catalogue once dequeued, so this saves hunting for their checkboxes."
            className="hover-tip hover-tip--below rounded-control border border-line bg-card px-3 py-1.5 text-ui-xs font-semibold text-secondary transition-colors duration-150 hover:border-line-accent hover:bg-card-hover hover:text-primary"
          >Unselect All ({checkedCount})</button>
          <button
            type="button"
            onClick={onDeleteSelected}
            data-tip="Removes the checked models from this environment's catalogue entirely. They come back next time you update the model list."
            className="hover-tip hover-tip--below flex items-center gap-1 rounded-control border border-err/40 bg-err/13 px-3 py-1.5 text-ui-xs font-semibold text-err transition-colors duration-150 hover:bg-err/22"
          >🗑 Delete Selected ({checkedCount})</button>
        </>
      )}
      {/* Split button hugs the right edge (mockup .split { margin-left:auto }) */}
      <div className="hover-tip hover-tip--below ml-auto"
        data-tip="Looks for models added to the site since the last check and adds them to this environment's catalogue. Existing models are left alone. The arrow offers a full rebuild, which re-checks every model from scratch and takes far longer.">
        <SplitButton
          mainLabel="Update New Models"
          running={discoveryRunning}
          onMainClick={onUpdateNew}
          dropdownLabel="Update All Models"
          onDropdownClick={onUpdateAll}
          showDropdown={showUpdateAll}
        />
      </div>
    </div>
  )
}
