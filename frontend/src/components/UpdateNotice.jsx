import { useEffect } from 'react'
import { useToast } from '../contexts/ToastContext'

/** Offers a reload when a new version is installed; main.jsx sends the event. */
const UpdateNotice = () => {
  const { addToast } = useToast()

  useEffect(() => {
    const offerReload = () => addToast({
      message: 'A new version of Fuze is ready.',
      duration: 0,
      action: { label: 'Reload', onClick: () => window.location.reload() },
    })
    window.addEventListener('fuzeUpdateReady', offerReload)
    return () => window.removeEventListener('fuzeUpdateReady', offerReload)
  }, [addToast])

  return null
}

export default UpdateNotice
