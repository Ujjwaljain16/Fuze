import { Link, useNavigate } from 'react-router';
import { Search } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';
import MarkedText from '../components/ui/MarkedText';
import { Button } from '../components/ui/Button';
import { cx, focusRing } from '../components/ui/classes';

// An illustration of a search result, written for this page; the marks come from the same code the app uses.
const EXAMPLE_QUERY = 'container removed, data lost';
const EXAMPLE_PASSAGE =
  'An image is a template and a container is its running copy. If you remove the container, the data inside it ' +
  'goes too. A volume lives outside, so the next one can pick it up.';

const STEPS = [
  ['Save a link', 'From the web app, the Chrome extension, or an Android phone’s share menu once Fuze is installed there.'],
  ['Fuze reads it', 'It takes the text of a page, or what is said and shown in a video, and indexes it by meaning.'],
  ['Find it again', 'Search in your own words, ask a question, or open a project to see what helps with it.'],
];

const FEATURES = [
  ['Reels and YouTube videos', 'Search what was said and shown in them, not only the caption. Speech in other languages can be found in English too.'],
  ['Search by meaning', 'Results match what you meant, not only the words you typed. The sentences that share your words are marked.'],
  ['Ask your bookmarks', 'Answers are written only from pages you saved, with a numbered source for each claim.'],
  ['Recommendations per project', 'Describe a project and its tasks, or let Gemini suggest the tasks, and Fuze lists the saved pages that fit.'],
  ['Notes, tags and categories', 'Add your own notes and tags when you save, and filter by category later.'],
  ['Your data stays yours', 'Export everything as a JSON file, or delete your account and all of it.'],
];

const linkClass = cx('rounded-sm text-small text-muted hover:text-ink', focusRing);

export default function FuzeLanding() {
  const navigate = useNavigate();
  const { isAuthenticated } = useAuth();

  const handleStartForFree = () => {
    if (isAuthenticated) {
      navigate('/dashboard');
    } else {
      navigate('/login?mode=signup');
    }
  };

  const primaryLabel = isAuthenticated ? 'Open your dashboard' : 'Create an account';

  return (
    <div className="landing min-h-screen bg-canvas text-ink">
      <header className="mx-auto flex max-w-[1120px] items-center justify-between gap-4 px-4 py-4 md:px-10">
        <a href="#top" className={cx('inline-flex items-center gap-2 rounded-sm text-title font-semibold', focusRing)}>
          <span aria-hidden="true" className="logo-mark size-5" />
          Fuze
        </a>
        <nav aria-label="Main" className="flex items-center gap-4 md:gap-6">
          <a href="#how-it-works" className={cx(linkClass, 'hidden sm:inline')}>How it works</a>
          <a href="#features" className={cx(linkClass, 'hidden sm:inline')}>Features</a>
          {!isAuthenticated && (
            <button type="button" onClick={() => navigate('/login')} className={linkClass}>Log in</button>
          )}
          <Button size="sm" variant="primary" onClick={handleStartForFree}>{isAuthenticated ? 'Dashboard' : 'Sign up'}</Button>
        </nav>
      </header>

      <main id="top">
        <section className="mx-auto grid max-w-[1120px] gap-12 px-4 pb-16 pt-10 md:px-10 md:pt-20 lg:grid-cols-[1fr_minmax(0,500px)] lg:items-center">
          <div>
            <h1 className="max-w-[16ch] text-[40px] font-semibold leading-[48px] tracking-[-0.02em] md:text-[48px] md:leading-[56px]">
              Save a link. Find it later by what was in it.
            </h1>
            <p className="mt-5 max-w-[52ch] text-read text-muted">
              Fuze reads the pages, Instagram Reels and YouTube videos you save. Search them in your own words, ask
              questions answered from them, and see which ones help with what you are building.
            </p>
            <div className="mt-8 flex flex-wrap gap-3">
              <Button variant="primary" onClick={handleStartForFree}>{primaryLabel}</Button>
              {!isAuthenticated && <Button onClick={() => navigate('/login')}>Log in</Button>}
            </div>
          </div>

          <figure className="rounded-lg border border-rule bg-field p-5 shadow-float">
            <div className="flex h-9 items-center gap-2 rounded-md border border-rule-strong px-3 text-body text-ink" aria-hidden="true">
              <Search className="size-4 text-faint" />
              {EXAMPLE_QUERY}
            </div>
            <div className="mt-5 border-t border-rule pt-4">
              <p className="text-body font-semibold text-ink">3 things about Docker</p>
              <p className="text-meta text-faint">Instagram Reel, said in the video, translated from Hindi</p>
              <blockquote className="mt-3 font-serif text-read text-ink">
                <MarkedText text={EXAMPLE_PASSAGE} against={EXAMPLE_QUERY} />
              </blockquote>
            </div>
            <figcaption className="mt-4 text-small text-muted">
              An example result. Sentences that share words with your search are marked.
            </figcaption>
          </figure>
        </section>

        <section id="how-it-works" className="border-t border-rule">
          <div className="mx-auto max-w-[1120px] px-4 py-16 md:px-10">
            <h2 className="text-heading font-semibold tracking-[-0.01em]">How it works</h2>
            <ol className="mt-8 grid gap-8 md:grid-cols-3">
              {STEPS.map(([title, body], i) => (
                <li key={title}>
                  <p className="text-small font-semibold text-accent tabular-nums">{i + 1}</p>
                  <h3 className="mt-1 text-title font-semibold">{title}</h3>
                  <p className="mt-2 max-w-[40ch] text-body text-muted">{body}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="features" className="border-t border-rule">
          <div className="mx-auto max-w-[1120px] px-4 py-16 md:px-10">
            <h2 className="text-heading font-semibold tracking-[-0.01em]">What you can do with it</h2>
            <dl className="mt-8 grid gap-x-12 gap-y-8 md:grid-cols-2">
              {FEATURES.map(([title, body]) => (
                <div key={title} className="border-t border-rule pt-4">
                  <dt className="text-body font-semibold">{title}</dt>
                  <dd className="mt-1 max-w-[52ch] text-body text-muted">{body}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        <section className="border-t border-rule">
          <div className="mx-auto flex max-w-[1120px] flex-wrap items-center justify-between gap-6 px-4 py-16 md:px-10">
            <div>
              <h2 className="text-heading font-semibold tracking-[-0.01em]">Start with one link.</h2>
              <p className="mt-2 text-body text-muted">Save a page, and search it as soon as Fuze has read it.</p>
            </div>
            <Button variant="primary" onClick={handleStartForFree}>{primaryLabel}</Button>
          </div>
        </section>
      </main>

      <footer className="border-t border-rule">
        <div className="mx-auto flex max-w-[1120px] flex-wrap items-center justify-between gap-4 px-4 py-8 text-small text-muted md:px-10">
          <p>Questions or feedback? Get in touch.</p>
          <ul className="flex flex-wrap gap-x-6 gap-y-2">
            <li><a href="mailto:jainujjwal1609@gmail.com" className={linkClass}>Email</a></li>
            <li><a href="https://github.com/Ujjwaljain16/Fuze" target="_blank" rel="noopener noreferrer" className={linkClass}>GitHub</a></li>
            <li><a href="https://www.linkedin.com/in/ujjwal-jain-306b60323/" target="_blank" rel="noopener noreferrer" className={linkClass}>LinkedIn</a></li>
            <li><Link to="/extension/download" className={linkClass}>Chrome extension</Link></li>
            <li><Link to="/privacy" className={linkClass}>Privacy</Link></li>
            <li><Link to="/terms" className={linkClass}>Terms</Link></li>
          </ul>
        </div>
      </footer>
    </div>
  );
}
