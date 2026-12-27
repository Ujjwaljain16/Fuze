import { useEffect } from 'react'

export const usePageTitle = (title) => {
  useEffect(() => {
    document.title = `${title} | Fuze`
    return () => { document.title = 'Fuze' }
  }, [title])
}
