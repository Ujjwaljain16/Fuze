import { Loader2 } from 'lucide-react';
import { cx } from './ui/classes';

const ICON_SIZE = { small: 16, medium: 20, large: 24 };

const Loader = ({ size = 'medium', fullScreen = false, message = 'Loading...' }) => (
  <div
    role="status"
    className={cx(
      'flex items-center justify-center gap-2 text-small text-muted',
      fullScreen && 'fixed inset-0 z-50 bg-canvas',
    )}
  >
    <Loader2 aria-hidden="true" size={ICON_SIZE[size] || ICON_SIZE.medium} className="animate-spin text-faint motion-reduce:animate-none" />
    {message && <span>{message}</span>}
  </div>
);

export default Loader;
