import { Check, X } from 'lucide-react';
import { cx } from '../ui/classes';

const REQUIREMENTS = [
  ['length', 'At least 8 characters'],
  ['letter', 'At least one letter'],
  ['number', 'At least one number'],
  ['special', 'At least one special character'],
];

export default function PasswordRequirements({ id, strengthLabel, errors }) {
  return (
    <div id={id} className="text-small">
      <p className="text-muted">
        Strength: <span className="font-medium text-ink">{strengthLabel}</span>
      </p>
      <ul className="mt-1 space-y-0.5">
        {REQUIREMENTS.map(([key, label]) => {
          const met = !errors[key];
          const Icon = met ? Check : X;
          return (
            <li key={key} className={cx('flex items-center gap-2', met ? 'text-muted' : 'text-ink')}>
              <Icon aria-hidden="true" className={cx('size-4', met ? 'text-accent' : 'text-danger')} />
              <span>{label}</span>
              <span className="sr-only">{met ? '(done)' : '(missing)'}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
