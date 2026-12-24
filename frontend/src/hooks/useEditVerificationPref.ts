import { useState, useEffect, useCallback } from 'react'
import { apiGet, apiPostOk } from '../api'

export function useEditVerificationPref() {
  const [editVerificationEnabled, setEditVerificationEnabledState] = useState(false)

  useEffect(() => {
    apiGet<{ editVerificationEnabled?: boolean }>('/api/get-ui-prefs', {})
      .then(prefs => {
        if (typeof prefs.editVerificationEnabled === 'boolean') {
          setEditVerificationEnabledState(prefs.editVerificationEnabled)
        }
      })
  }, [])

  const setEditVerificationEnabled = useCallback((enabled: boolean) => {
    setEditVerificationEnabledState(enabled)
    void apiPostOk('/api/save-ui-prefs', { editVerificationEnabled: enabled })
  }, [])

  return { editVerificationEnabled, setEditVerificationEnabled }
}
