import { Link } from 'react-router'
import { EmptyState } from '../components/ui/States'
import { buttonClass } from '../components/ui/classes'

export default function NotFound() {
  return (
    <div className="page min-h-screen px-4 py-10 md:px-10">
      <EmptyState title="Page not found" actions={<Link to="/" className={buttonClass({ variant: 'primary' })}>Go to Fuze</Link>}>
        This address doesn&apos;t lead anywhere. Check it for typos, or start from the home page.
      </EmptyState>
    </div>
  )
}
