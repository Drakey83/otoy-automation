import { fuzzyScore } from './fuzzySearch'
import { displayName, type NamedLikeAModel } from './modelDisplayName'

/** Typo-tolerant ranking, best match first, ties by name - the step the Catalog and the
 *  Add-models panel had written out identically (C23). A misspelled query ("nanobanan",
 *  "seadance") still surfaces the model instead of returning nothing.
 *
 *  SCORES THE DISPLAY NAME (G9, owner decision 2026-09-11). It used to score the CATALOGUE
 *  name, which is the app's internal key and carries a "[V2V]"-style suffix the site never
 *  shows - so typing "v2v" found models in the Catalog and the Add-models panel and nothing in
 *  the schedule form's picker, which had always scored the display name. Three searches in one
 *  app answered the same query three ways, and the two that disagreed were matching against
 *  text the person has never seen on screen. Now all three score what is actually written on
 *  the card. The TIE-BREAK follows for the same reason: ordering by a hidden suffix puts
 *  equally-good matches in an order with no visible explanation. Narrowing by type is what the
 *  type filter is for. */
export function rankByName<T extends NamedLikeAModel>(list: T[], q: string): T[] {
  return list
    .map(m => ({ m, s: fuzzyScore(q, displayName(m)) }))
    .filter(x => x.s > 0)
    .sort((a, b) => b.s - a.s || displayName(a.m).localeCompare(displayName(b.m)))
    .map(x => x.m)
}
