import { useState, useEffect, useCallback } from 'react'
import { apiGet, apiPostOk } from '../api'

export function useMyFavorites() {
  const [names, setNames] = useState<Set<string>>(new Set())

  useEffect(() => {
    apiGet<string[]>('/my_favorites.json', [])
      .then((data: string[]) => setNames(new Set(Array.isArray(data) ? data : [])))
  }, [])

  const save = useCallback((next: Set<string>) => {
    void apiPostOk('/api/my-favorites', [...next])
  }, [])

  const toggle = useCallback((name: string) => {
    setNames(prev => {
      const next = new Set(prev)
      if (next.has(name)) next.delete(name)
      else next.add(name)
      save(next)
      return next
    })
  }, [save])

  return { myFavNames: names, toggleMyFav: toggle }
}
