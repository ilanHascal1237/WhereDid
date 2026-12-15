import { useEffect, useState } from 'react'

const isAdminHash = () => typeof window !== 'undefined' && window.location.hash === '#admin'

/** True while the URL hash is exactly #admin; follows hash changes. */
export function useAdminHash(): boolean {
  const [admin, setAdmin] = useState(isAdminHash)
  useEffect(() => {
    const onChange = () => setAdmin(isAdminHash())
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  return admin
}
