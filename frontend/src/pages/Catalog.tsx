import { useState, useMemo, useCallback } from 'react'
import { useArrivalSweep } from '../hooks/useArrivalSweep'
import type { Model } from '../types'
import { SECTION_LABEL_STRONG } from '../ui'
import { AppHead } from '../components/AppHead'
import { ModelCard } from '../components/ModelCard'
import { PillBar } from '../components/PillBar'
import { BatchActionsBar } from '../components/BatchActionsBar'
import { MinimizeToTrayButton } from '../components/MinimizeToTrayButton'
import { rankByName } from '../utils/rankByName'
import { ALL_TYPES } from '../utils/modelTypes'
import { useUnpublishedFilter } from '../hooks/useUnpublishedFilter'
import { FullRefreshModal } from '../components/FullRefreshModal'
import { BatchDeleteModal } from '../components/BatchDeleteModal'
import { useEnvironments } from '../hooks/useEnvironments'
import { useProgressiveMount } from '../hooks/useProgressiveMount'
import { useWindowedRows } from '../hooks/useWindowedRows'
import { SearchField } from '../components/SearchField'
import { GridMessage, gridState } from '../components/GridMessage'
import { CatalogKey } from '../components/CatalogKey'

const TYPE_NAMES: Record<string, string> = {
  T2I: 'Text to Image', I2I: 'Image to Image', T2V: 'Text to Video',
  I2V: 'Image to Video', V2V: 'Video to Video', I23D: 'Image to 3D',
  T2A: 'Text to Audio', A2A: 'Audio to Audio', T2T: 'Text to Text',
}

interface Props {
  models: Model[]
  /** Still fetching the catalogue. Without this the empty state is a lie told at the worst
   *  moment: the first paint has no models yet, so "No models match the current filters"
   *  appears on a cold start and sends the reader to clear a filter that was never set. */
  loading: boolean
  myFavNames: Set<string>
  onToggleActive: (name: string) => void
  onToggleMyFav: (name: string) => void
  onSetAllActive: (names: string[]) => void
  onDeleteModels: (names: string[]) => void
  discoveryRunning: boolean
  onRunDiscovery: () => Promise<{ started: boolean; reason?: string }>
  onRunDiscoveryFull: () => Promise<{ started: boolean; reason?: string }>
}

// The cap belongs on the STAGGER, never on the set of animated elements. This constant used to
// decide which items got an entrance animation AT ALL, and an item with none is drawn
// immediately while the ones before it are still invisible waiting their turn — a grid with a
// hole in it. It is gone; --cascade-cap (index.css, sized to the window by useCascadeCap) caps
// the DELAY instead, so a 4K screen showing ~620 items gets a cap of 700 rather than 24, and
// everything past it arrives WITH the sweep rather than ahead of it.
// Do not reintroduce this. The mount cost it was guarding against lives in useProgressiveMount.

export function Catalog({
  models, loading, myFavNames, onToggleActive, onToggleMyFav, onSetAllActive, onDeleteModels,
  discoveryRunning, onRunDiscovery, onRunDiscoveryFull,
}: Props) {
  const [search, setSearch] = useState('')
  const [typeFilter, setTypeFilter] = useState<string | null>(null)
  // The Unpublished pill's state and its gate, in the one hook both pill rows share (C23).
  const { envHasUnpublished, setUnpubOnly, unpubActive } = useUnpublishedFilter(models)
  const [checked, setChecked] = useState<Set<string>>(new Set())
  const [fullRefreshOpen, setFullRefreshOpen] = useState(false)
  const [batchDeleteOpen, setBatchDeleteOpen] = useState(false)
  const { environments, active: activeEnv } = useEnvironments()
  // Assume master until we know. This gates whether the catalogue offers destructive
  // catalogue-wide actions, and the old behaviour while loading was identical - it just got
  // there by pretending the environment was dev rather than by saying so.
  const isMasterEnv = (activeEnv ? environments?.[activeEnv]?.is_master : undefined) ?? true

  // Whether the initial cascading reveal has already happened — see the
  // identical, corrected comment in Dashboard.tsx. A per-name "seen" set was
  // tried first and didn't work: a freshly-added/newly-activated card is
  // ALWAYS unseen, so it never skipped the stagger delay. This flag is
  // page-level, and flips true only after the first render that actually
  // HAD models — models load async, so flipping after the first render
  // (always an empty grid) killed the load-in cascade entirely. Every card
  // added or moved between sections after the first populated render gets
  // index 0 (no delay).
  // The same latch the queue uses, and for the same reason: a ref died with the mount, and
  // App.tsx remounts the page on every tab switch. See useArrivalSweep.

  const availableTypes = useMemo(() => {
    const seen = new Set<string>()
    for (const m of models) seen.add(m.type.toUpperCase())
    return ALL_TYPES.filter(t => seen.has(t))
  }, [models])

  const filtered = useMemo(() => {
    let list = models
    if (typeFilter) list = list.filter(m => m.type.toUpperCase() === typeFilter)
    // Narrows ON TOP of the type, not instead of it — see PillBar's Unpublished note. So
    // "T2V + Unpublished" is the unpublished video models, "ALL + Unpublished" is all of them.
    if (unpubActive) list = list.filter(m => m.unpublished)
    const q = search.trim()
    // Typo-tolerant: score every model, keep the matches, best-first - the shared step (C23).
    if (q) list = rankByName(list, q)
    return list
  }, [models, typeFilter, unpubActive, search])

  // Active-first (queue order), then catalog alphabetically — same grouping
  // the real catalog.html grid uses, just expressed as two sections
  // instead of a DOM-reorder trick.
  const active = useMemo(() => filtered.filter(m => m.active), [filtered])
  const catalog = useMemo(
    () => search.trim()
      // While searching, keep the best-match-first order from `filtered`.
      ? filtered.filter(m => !m.active)
      : [...filtered.filter(m => !m.active)].sort((a, b) => a.name.localeCompare(b.name)),
    [filtered, search],
  )

  // MOUNTED ACROSS FRAMES — the same fix as the Add-models grid, for the same measured reason.
  // This grid builds 1,147 cards in one blocking burst while its own entrance cascade is trying
  // to animate through it. Everything still renders, and within a few frames the grid is exactly
  // what it was; only the timing changes, so the sweep runs on frames that are not starved.
  //
  // Reset when the SHAPE of the list changes — a category or search change makes it a different
  // list. Its length alone is not enough: two different filters can yield the same count.
  // WINDOWED FIRST, THEN PACED. The window decides which rows are worth building — measured from
  // the grid's own resolved columns, a real card's height and the scroller's own height, so it is
  // right on a laptop and on a 4K screen without being told which it is on. Progressive mounting
  // then paces THAT set across frames, which is a few hundred cards rather than eleven hundred and
  // completes in two or three frames instead of nine.
  const win = useWindowedRows(catalog.length, `${search}|${typeFilter}|${catalog.length}`)
  const windowed = catalog.slice(win.start, win.end)
  // WITHOUT win.start IN THE KEY, and that omission is the fix rather than an oversight.
  // useProgressiveMount re-seeds to 48 whenever its key changes, and win.start changes every time
  // you scroll ONE ROW — so every row crossed dropped the grid from its windowed set (about 136
  // cards on a laptop, 360 at 4K) to 48 for at least one painted frame, then re-paced at 120 a
  // frame. That is the hole in the grid coming back by a fourth road, and I shipped it yesterday.
  //
  // Pacing the window is redundant anyway: the whole point of windowing is that the set is small
  // enough to build at once. What pacing is still for is the FIRST paint, and the search and
  // filter keys below still trigger that.
  const catalogMounted = useProgressiveMount(
    windowed.length, `${search}|${typeFilter}|${catalog.length}`)

  // NOT AFTER THE FIRST RENDER — AFTER THE LAST ONE. This flipped as soon as `models` arrived,
  // and that is one render, not one sweep: progressive mounting puts 48 cards on screen in that
  // first render and the remaining thousand over the frames after it. Every card mounting after
  // the flip took index 0, which means delay 0, which means it appeared INSTANTLY while the
  // first forty-eight were still waiting their turn.
  //
  // ON A LAPTOP THAT IS INVISIBLE. About fifty cards fit on screen, so the whole visible area is
  // inside the first chunk and the sweep looks perfect. At 4K, two hundred are on screen and the
  // boundary sits in the middle of the view: a band that has swept, a band still waiting, and
  // everything past 48 already solid. Reported three times, from a 4K screen every time, and both
  // cascade suites run at 1600x1000 where it cannot appear.
  //
  // This is the hole-in-the-grid bug the retired cap in useFrozenIndex describes, reached by a
  // different road: that one capped which items animate, this one gave them a delay of zero.
  // The rule is the same either way — nothing decides by position what an item gets.
  // The catalogue's arrival is finished only when every windowed row has actually mounted —
  // a different question from the queue's, which is why the CONDITION stays here and only the
  // latch is shared. At 4K two hundred cards are on screen at once and the boundary used to
  // sit in the middle of the view.
  const [hasRevealed] = useArrivalSweep(
    'catalogue', models.length > 0 && catalogMounted >= windowed.length)

  const toggleChecked = useCallback((name: string) => {
    setChecked(prev => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name); else next.add(name)
      return next
    })
  }, [])

  // Select All / Dequeue All act ONLY on the currently-shown models (the active
  // type filter + any search) — NOT the whole catalog. With T2I selected,
  // "Select All" queues just those T2I models, not all 1096. Models active in
  // OTHER categories are preserved (onSetAllActive replaces the entire active
  // set, so the out-of-filter actives are carried forward explicitly). When the
  // filter is ALL with no search, `filtered` is the whole catalog, so both
  // still behave as a true select-all / clear-all.
  const handleSelectAll = useCallback(() => {
    const shown = new Set(filtered.map(m => m.name))
    const keepOthers = models.filter(m => m.active && !shown.has(m.name)).map(m => m.name)
    onSetAllActive([...keepOthers, ...filtered.map(m => m.name)])
  }, [models, filtered, onSetAllActive])

  const handleDequeueAll = useCallback(() => {
    const shown = new Set(filtered.map(m => m.name))
    // Keep everything active that is NOT in the current filter; drop the shown ones.
    onSetAllActive(models.filter(m => m.active && !shown.has(m.name)).map(m => m.name))
  }, [models, filtered, onSetAllActive])

  const handleConfirmBatchDelete = useCallback(() => {
    onDeleteModels([...checked])
    setChecked(new Set())
    setBatchDeleteOpen(false)
  }, [checked, onDeleteModels])

  const handleUpdateNew = useCallback(async () => {
    const res = await onRunDiscovery()
    if (!res.started && res.reason) console.warn('[Catalog] discovery not started:', res.reason)
  }, [onRunDiscovery])

  const handleConfirmFullRefresh = useCallback(async () => {
    setFullRefreshOpen(false)
    await onRunDiscoveryFull()
  }, [onRunDiscoveryFull])

  const unpubCount = useMemo(() => models.filter(m => m.unpublished).length, [models])
  // The heading names BOTH filters, because two are now possible at once and a heading
  // that said only "Text to Video" while hiding 172 of them would be lying by omission.
  const categoryTitle = (typeFilter ? (TYPE_NAMES[typeFilter] ?? typeFilter) : 'All Models')
    + (unpubActive ? ' · Unpublished' : '')

  return (
    <div className="flex h-full flex-col overflow-hidden">
      <AppHead eyebrow="Catalog" title="Model Catalog" env={activeEnv ?? undefined}>
        <div className="flex items-center gap-3">
          <span
            className="hover-tip hover-tip--below text-ui-xs text-secondary"
            data-tip="How many models match what's on screen right now — the search box and the type filter both narrow it."
          >
            {filtered.length} result{filtered.length !== 1 ? 's' : ''}
          </span>
          <MinimizeToTrayButton compact />
        </div>
      </AppHead>

      {/* Search row (mockup .sf-toolbar) */}
      <div className="flex flex-shrink-0 flex-wrap items-center gap-2 border-b border-line px-4 py-2.5">
        <SearchField
          className="min-w-[170px] flex-1"
          value={search}
          onChange={setSearch}
          focusOnSlash
          label="Search models by name"
          placeholder="Search 1000+ models…"
          tip="Filters the list as you type. Matches the model's name — combine it with a type code below to narrow further. Press / from anywhere to jump here."
        />
      </div>

      {/* Category pills row (mockup .sf-pillrow) */}
      <div className="flex-shrink-0 border-b border-line px-4 py-2.5">
        <PillBar
          types={availableTypes}
          active={typeFilter}
          onChange={setTypeFilter}
          unpublishedOn={unpubActive}
          onToggleUnpublished={envHasUnpublished ? () => setUnpubOnly(v => !v) : undefined}
          unpublishedCount={unpubCount}
        />
      </div>

      {/* Actions row (mockup .sf-actions) — drop shadow instead of a hard
          rule, same treatment as the Dashboard header/sidebar: the toolbar
          reads as a raised panel casting a shadow onto the model grid below,
          making the grid itself feel like the prominent surface. */}
      <div className="relative z-10 flex-shrink-0 px-4 py-2 shadow-[var(--shadow-panel)]">
        <BatchActionsBar
          checkedCount={checked.size}
          onSelectAll={handleSelectAll}
          onClearSelection={() => setChecked(new Set())}
          onDequeueAll={handleDequeueAll}
          onDeleteSelected={() => setBatchDeleteOpen(true)}
          discoveryRunning={discoveryRunning}
          onUpdateNew={handleUpdateNew}
          onUpdateAll={() => setFullRefreshOpen(true)}
          showUpdateAll={isMasterEnv}
        />
      </div>

      <div className="flex-shrink-0 px-4 pt-3 pb-1.5">
        <div className="text-ui-lg font-light tracking-label text-primary">{categoryTitle}</div>
        <div className={`mt-px ${SECTION_LABEL_STRONG}`}>Models</div>
        <CatalogKey />
      </div>

      {/* overflow-y-scroll + scrollbar-gutter:stable — see the matching
          comment in Dashboard.tsx's queue grid: forcing the scrollbar track
          permanently present (not just reserving its gutter) guarantees
          available width never shifts as filtered results change, on every
          rendering engine — scrollbar-gutter alone had engine-specific gaps. */}
      <div
        ref={win.scrollRef}
        // `relative` SO THE WINDOWER MEASURES AGAINST THIS BOX. offsetTop is relative to the
        // nearest POSITIONED ancestor, and without this that was #root — so the anchor's
        // position included about 250px of header and toolbar that do not scroll. The
        // window thought it was three rows higher up the list than it was, spending its
        // overscan upward and leaving roughly one row of buffer below, which is the
        // direction people actually flick.
        className="relative grid flex-1 content-start gap-cozy overflow-y-scroll [scrollbar-gutter:stable] px-4 pt-1.5 pb-3.5 [grid-template-columns:repeat(auto-fill,minmax(146px,1fr))]"
      >
        {gridState(loading, models.length, filtered.length) === 'loading' ? (
          <GridMessage title="Loading the catalogue…" />
        ) : gridState(loading, models.length, filtered.length) === 'empty' ? (
          <GridMessage icon="◻" title="No models match the current filters"
                       hint="Clear the search box, or pick a different type" />
        ) : (
          <>
            {active.length > 0 && (
              <div className={`col-[1/-1] pt-1.5 pb-0.5 ${SECTION_LABEL_STRONG}`}>
                <span
                  className="hover-tip hover-tip--below"
                  data-tip="Models in the run queue — these are what Start Run will actually run, and they appear as cards on the Dashboard. Click a model's tick to add or remove it."
                >Active — {active.length}</span>
              </div>
            )}
            {active.map((m, i) => {
              return (
                <ModelCard
                  key={m.name}
                  model={m}
                  index={hasRevealed ? 0 : i}
                  // See the matching note in AddModelsPanel: an entrance animation that
                  // replays on every keystroke makes filtered results look like they are
                  // jumping around. While a query is active, results appear at once, in
                  // best-match order.
                  animate={!search.trim() && !hasRevealed}
                  isMyFav={myFavNames.has(m.name)}
                  onToggleActive={onToggleActive}
                  onToggleMyFav={onToggleMyFav}
                  checked={checked.has(m.name)}
                  onToggleChecked={toggleChecked}
                />
              )
            })}
            {catalog.length > 0 && (
              <div className={`col-[1/-1] mt-1 border-t border-line pt-1.5 pb-0.5 ${SECTION_LABEL_STRONG}`}>
                <span
                  className="hover-tip hover-tip--below"
                  data-tip="Every other model found on the site for this environment. Nothing here runs until you add it to the queue above."
                >Catalog</span>
              </div>
            )}
            {/* The count CONTINUES from the Active section rather than restarting, so
                Catalog runs ONE sweep like the Dashboard queue and the Add-Models pills
                do. Restarting at 0 here meant two cascades ran at the same time and twice as
                many cards animated — the same animation reading differently depending which
                screen you were on, which is what the user reported. */}
            {/* THE ROWS ABOVE, AS HEIGHT RATHER THAN CARDS. This is what keeps the scrollbar
                honest: the total height is arithmetic — uniform rows, known count — so the full
                length is reserved from the first frame and the list never "grows" under the
                thumb. That was the objection that sank windowing here before, and it is the one
                thing this has to get right. */}
            {/* ALWAYS RENDERED, even at zero height, and that is the fix rather than a detail.
                The window measures where this block starts from THIS element, because it is the
                one thing here that does not move. The first version measured from the first built
                card — which sits below this spacer, so its position included how far we had
                already scrolled. The measurement contained its own output: scroll down, the
                spacer grows, the probe moves with it, the maths concludes we are higher up than
                we are, the window jumps back, and round again until React gave up and the window
                went blank. */}
            <div
              ref={win.anchorRef}
              aria-hidden="true"
              className="col-[1/-1]"
              style={{ height: win.padTop }}
            />
            {windowed.slice(0, catalogMounted).map((m, i) => {
              return (
                <ModelCard
                  key={m.name}
                  // The first built card gives its HEIGHT and nothing else. Where the block
                  // starts comes from the spacer above, which cannot move.
                  rootRef={i === 0 ? win.probeRef : undefined}
                  model={m}
                  index={hasRevealed ? 0 : active.length + i}
                  animate={!search.trim() && !hasRevealed}
                  isMyFav={myFavNames.has(m.name)}
                  onToggleActive={onToggleActive}
                  onToggleMyFav={onToggleMyFav}
                  checked={checked.has(m.name)}
                  onToggleChecked={toggleChecked}
                />
              )
            })}
            {/* Always rendered — see the note on the queue grid's spacer: dropping it at zero
                height takes a row gap with it and the grid shrinks exactly as the scroll
                reaches the end, which is what clamps the position back. */}
            <div aria-hidden="true" className="col-[1/-1]" style={{ height: win.padBottom }} />
          </>
        )}
      </div>

      <FullRefreshModal open={fullRefreshOpen} onClose={() => setFullRefreshOpen(false)} onConfirm={handleConfirmFullRefresh} />
      <BatchDeleteModal open={batchDeleteOpen} names={[...checked]} models={models} onClose={() => setBatchDeleteOpen(false)} onConfirm={handleConfirmBatchDelete} />
      {/* DiscoveryResultModal moved to App level so it shows on any tab. */}
    </div>
  )
}
