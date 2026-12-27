import { useState, useRef } from 'react';
import { Eye, EyeOff } from 'lucide-react';
import { Link, useNavigate, useSearchParams } from 'react-router';
import { useAuth } from '../contexts/AuthContext';
import { getSafeInternalRedirect } from '../utils/urlSafety';
import { startGoogleOAuth } from '../services/oauth';
import { Button, IconButton } from '../components/ui/Button';
import { cx, focusRing } from '../components/ui/classes';
import { FormField, TextField } from '../components/ui/Field';
import PasswordRequirements from '../components/auth/PasswordRequirements';

export default function FuzeAuth() {
  const [searchParams] = useSearchParams();
  const initialMode = searchParams.get('mode') === 'signup' ? false : true;
  const [isLogin, setIsLogin] = useState(initialMode);
  const [showPassword, setShowPassword] = useState(false);
  const [formData, setFormData] = useState({
    name: '',
    username: '',
    email: '',
    password: '',
    confirmPassword: ''
  });
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');
  const [loading, setLoading] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [passwordErrors, setPasswordErrors] = useState({});
  const [passwordStrength, setPasswordStrength] = useState({
    score: 0,
    label: '',
    color: ''
  });
  const [passwordsMatch, setPasswordsMatch] = useState(null);
  const navigate = useNavigate();
  const { login, register } = useAuth();
  const submitRef = useRef(false); // Prevent duplicate submissions

  // Password validation functions
  const validatePasswordStrength = (password) => {
    const errors = {};
    let score = 0;

    if (password.length < 8) {
      errors.length = 'At least 8 characters';
    } else {
      score += 1;
    }

    if (!/[A-Za-z]/.test(password)) {
      errors.letter = 'At least one letter';
    } else {
      score += 1;
    }

    if (!/\d/.test(password)) {
      errors.number = 'At least one number';
    } else {
      score += 1;
    }

    // Optional: special character check
    if (!/[!@#$%^&*(),.?":{}|<>]/.test(password)) {
      errors.special = 'At least one special character';
    } else {
      score += 1;
    }

    // Check for common patterns (bonus points)
    if (password.length >= 12) score += 1;
    if (/[A-Z]/.test(password) && /[a-z]/.test(password)) score += 1;

    let label, color;
    if (score < 3) {
      label = 'Weak';
      color = '#ef4444'; // red
    } else if (score < 5) {
      label = 'Fair';
      color = '#f59e0b'; // amber
    } else if (score < 7) {
      label = 'Good';
      color = '#3b82f6'; // blue
    } else {
      label = 'Strong';
      color = '#22c55e'; // green
    }

    return { errors, strength: { score, label, color } };
  };

  const checkPasswordsMatch = (password, confirmPassword) => {
    if (!confirmPassword) return null;
    return password === confirmPassword;
  };

  const handleInputChange = (e) => {
    const { name, value } = e.target;
    const newFormData = {
      ...formData,
      [name]: value
    };

    setFormData(newFormData);

    // Real-time password validation (only for signup mode)
    if (name === 'password' && !isLogin) {
      const { errors, strength } = validatePasswordStrength(value);
      setPasswordErrors(errors);
      setPasswordStrength(strength);

      // Also check if passwords match when password changes
      if (newFormData.confirmPassword) {
        setPasswordsMatch(checkPasswordsMatch(value, newFormData.confirmPassword));
      }
    }

    // Real-time confirm password validation
    if (name === 'confirmPassword') {
      setPasswordsMatch(checkPasswordsMatch(newFormData.password, value));
    }
  };

  const handleSubmit = async (e) => {
    e && e.preventDefault && e.preventDefault();
    
    // Prevent duplicate submissions
    if (isSubmitting || submitRef.current) {
      return;
    }
    
    setError('');
    setSuccess('');
    setIsSubmitting(true);
    setLoading(true);
    submitRef.current = true;
    
    try {
      if (isLogin) {
        if (!formData.email && !formData.username) {
          setError('Enter your email or username.');
          setIsSubmitting(false);
          setLoading(false);
          submitRef.current = false;
          return;
        }
        if (!formData.password) {
          setError('Enter your password.');
          setIsSubmitting(false);
          setLoading(false);
          submitRef.current = false;
          return;
        }
        const identifier = formData.email || formData.username;
        
        const result = await login(identifier, formData.password);
        
        if (result.success) {
          // Honor ?redirect= (e.g. set by ShareHandler sending a logged-out
          // user through login) so they land back where they meant to go,
          // instead of always being dumped on /dashboard and losing context.
          const redirectTo = getSafeInternalRedirect(searchParams.get('redirect'));
          setSuccess(redirectTo === '/dashboard' ? 'Logged in. Opening your dashboard…' : 'Logged in. Taking you back…');
          // Navigate immediately - no artificial delay
          navigate(redirectTo);
        } else {
          setError(result.error || "Couldn't log in. Try again.");
          setIsSubmitting(false);
          setLoading(false);
          submitRef.current = false;
        }
      } else {
        // Signup validation
        if (!formData.username || !formData.email || !formData.password || !formData.confirmPassword || !formData.name) {
          setError('Fill in every field.');
          setIsSubmitting(false);
          setLoading(false);
          submitRef.current = false;
          return;
        }

        // Password strength validation
        if (Object.keys(passwordErrors).length > 0) {
          setError('Choose a password that meets every requirement below.');
          setIsSubmitting(false);
          setLoading(false);
          submitRef.current = false;
          return;
        }

        // Password matching validation
        if (passwordsMatch === false) {
          setError('Passwords do not match.');
          setIsSubmitting(false);
          setLoading(false);
          submitRef.current = false;
          return;
        }

        if (passwordsMatch !== true) {
          setError('Type the password again to confirm it.');
          setIsSubmitting(false);
          setLoading(false);
          submitRef.current = false;
          return;
        }

        const result = await register(formData.username, formData.email, formData.password, formData.name);
        if (result.success) {
          // Registering returns no session, so sign in with what was just typed and go on as a login does.
          const signedIn = await login(formData.email, formData.password);
          if (signedIn.success) {
            const redirectTo = getSafeInternalRedirect(searchParams.get('redirect'));
            setSuccess('Account created. Opening Fuze…');
            navigate(redirectTo);
            return;
          }
          setSuccess('Account created. Log in to continue.');
          // Clear form
          setFormData({
            name: '',
            username: '',
            email: '',
            password: '',
            confirmPassword: ''
          });
          setPasswordErrors({});
          setPasswordStrength({ score: 0, label: '', color: '' });
          setPasswordsMatch(null);
          // Switch to login mode after 2 seconds
          setTimeout(() => {
            setIsLogin(true);
            setSuccess('Log in with your new account.');
            setIsSubmitting(false);
            setLoading(false);
            submitRef.current = false;
          }, 2000);
        } else {
          setError(result.error || "Couldn't create the account. Try again.");
          setIsSubmitting(false);
          setLoading(false);
          submitRef.current = false;
        }
      }
    } catch {
      setError('Something went wrong. Try again.');
      setIsSubmitting(false);
      setLoading(false);
      submitRef.current = false;
    }
  };


  const switchMode = (loginState) => {
    if (loading || isSubmitting) return;
    setIsLogin(loginState);
    setError('');
    setSuccess('');
    setPasswordErrors({});
    setPasswordStrength({ score: 0, label: '', color: '' });
    setPasswordsMatch(null);
    setIsSubmitting(false);
    setLoading(false);
    submitRef.current = false;
  };

  const busy = loading || isSubmitting;
  const passwordType = showPassword ? 'text' : 'password';
  const tab = (active) => cx(
    'h-8 flex-1 rounded-sm text-body font-medium',
    active ? 'bg-field text-ink shadow-[0_0_0_1px_var(--rule)]' : 'text-muted hover:text-ink',
    focusRing,
  );

  return (
    <div className="page flex min-h-screen flex-col items-center px-4 pb-16 pt-10 md:pt-16">
      <div className="w-full max-w-[400px]">
        <Link to="/" className={cx('inline-flex items-center gap-2 rounded-sm text-title font-semibold text-ink', focusRing)}>
          <span aria-hidden="true" className="logo-mark size-5" />
          Fuze
        </Link>
        <h1 className="mt-8 text-heading font-semibold tracking-[-0.01em] text-ink">
          {isLogin ? 'Log in to Fuze' : 'Create your Fuze account'}
        </h1>
        <p className="mt-1 text-small text-muted">
          Save links, search them by meaning, and ask questions answered from your own pages.
        </p>

        <div role="group" aria-label="Log in or sign up" className="mt-6 flex gap-1 rounded-md bg-rail p-1">
          <button type="button" className={tab(isLogin)} aria-pressed={isLogin} onClick={() => switchMode(true)} disabled={busy}>Log in</button>
          <button type="button" className={tab(!isLogin)} aria-pressed={!isLogin} onClick={() => switchMode(false)} disabled={busy}>Sign up</button>
        </div>

        <div aria-live="polite" className="mt-4 empty:hidden">
          {error && <p role="alert" className="rounded-md border border-danger/40 px-3 py-2 text-small text-danger">{error}</p>}
          {success && <p className="rounded-md border border-rule px-3 py-2 text-small text-ink">{success}</p>}
        </div>

        <form className="mt-5 space-y-4" onSubmit={handleSubmit} aria-busy={busy}>
          {!isLogin && (
            <>
              <FormField label="Full name" htmlFor="auth-name">
                <TextField id="auth-name" name="name" value={formData.name} onChange={handleInputChange} placeholder="Your name" autoComplete="name" disabled={busy} />
              </FormField>
              <FormField label="Username" htmlFor="auth-username">
                <TextField id="auth-username" name="username" value={formData.username} onChange={handleInputChange} placeholder="Choose a username" autoComplete="username" disabled={busy} />
              </FormField>
            </>
          )}
          <FormField label={isLogin ? 'Email or username' : 'Email'} htmlFor="auth-email">
            <TextField
              id="auth-email"
              type={isLogin ? 'text' : 'email'}
              name="email"
              value={formData.email}
              onChange={handleInputChange}
              placeholder={isLogin ? 'Your email or username' : 'Your email'}
              autoComplete={isLogin ? 'username' : 'email'}
              disabled={busy}
            />
          </FormField>

          <FormField label="Password" htmlFor="auth-password">
            <div className="flex gap-1">
              <TextField
                id="auth-password"
                className="flex-1"
                type={passwordType}
                name="password"
                value={formData.password}
                onChange={handleInputChange}
                placeholder={isLogin ? 'Your password' : 'Create a password'}
                autoComplete={isLogin ? 'current-password' : 'new-password'}
                aria-invalid={!isLogin && formData.password && Object.keys(passwordErrors).length > 0 ? 'true' : undefined}
                aria-describedby={!isLogin ? 'password-requirements' : undefined}
                disabled={busy}
              />
              <IconButton
                icon={showPassword ? EyeOff : Eye}
                label={showPassword ? 'Hide password' : 'Show password'}
                aria-pressed={showPassword}
                onClick={() => setShowPassword(!showPassword)}
              />
            </div>
            {isLogin && (
              <Link to="/reset-password" className={cx('mt-1.5 inline-block rounded-sm text-small text-accent hover:underline', focusRing)}>
                Forgot your password?
              </Link>
            )}
          </FormField>

          {!isLogin && formData.password && (
            <PasswordRequirements
              id="password-requirements"
              strengthLabel={passwordStrength.label}
              errors={passwordErrors}
            />
          )}

          {!isLogin && (
            <FormField label="Confirm password" htmlFor="auth-confirm-password">
              <TextField
                id="auth-confirm-password"
                type={passwordType}
                name="confirmPassword"
                value={formData.confirmPassword}
                onChange={handleInputChange}
                placeholder="Type the password again"
                autoComplete="new-password"
                aria-invalid={passwordsMatch === false ? 'true' : undefined}
                aria-describedby="confirm-status"
                disabled={busy}
              />
              <p id="confirm-status" className={cx('mt-1 text-meta', passwordsMatch === false ? 'text-danger' : 'text-faint')}>
                {passwordsMatch === true ? 'Passwords match' : passwordsMatch === false ? 'Passwords do not match' : ' '}
              </p>
            </FormField>
          )}

          <Button type="submit" variant="primary" className="w-full" disabled={busy}>
            {busy ? (isLogin ? 'Logging in…' : 'Creating your account…') : (isLogin ? 'Log in' : 'Create account')}
          </Button>
        </form>
        {!isLogin && (
          <p className="mt-3 text-small text-muted">
            By creating an account, by email or with Google, you agree to the{' '}
            <Link to="/terms" className={cx('rounded-sm text-accent hover:underline', focusRing)}>terms</Link> and{' '}
            <Link to="/privacy" className={cx('rounded-sm text-accent hover:underline', focusRing)}>privacy policy</Link>.
          </p>
        )}

        <div className="my-5 flex items-center gap-3 text-meta text-faint" aria-hidden="true">
          <span className="h-px flex-1 bg-rule" />
          or
          <span className="h-px flex-1 bg-rule" />
        </div>

        <Button
          className="w-full"
          disabled={busy}
          onClick={() => {
            try {
              startGoogleOAuth(undefined, searchParams.get('redirect'))
            } catch (err) {
              setError(err.message)
            }
          }}
        >
          Continue with Google
        </Button>

        <p className="mt-6 text-center text-small text-muted">
          {isLogin ? 'New to Fuze? ' : 'Already have an account? '}
          <button
            type="button"
            onClick={() => switchMode(!isLogin)}
            disabled={busy}
            className={cx('rounded-sm font-medium text-accent hover:underline', focusRing)}
          >
            {isLogin ? 'Sign up' : 'Log in'}
          </button>
        </p>
      </div>
    </div>
  );
}
