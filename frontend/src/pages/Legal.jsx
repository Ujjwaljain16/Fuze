import { Link } from 'react-router'
import { cx, focusRing } from '../components/ui/classes'
import { usePageTitle } from '../hooks/usePageTitle'

const CONTACT = 'jainujjwal1609@gmail.com'
const linkClass = cx('rounded-sm text-accent hover:underline', focusRing)

const Out = ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer" className={linkClass}>{children}</a>
const Contact = () => <a href={`mailto:${CONTACT}`} className={linkClass}>{CONTACT}</a>

const Section = ({ title, children }) => (
  <section className="mt-8">
    <h2 className="text-title font-semibold text-ink">{title}</h2>
    <div className="mt-2 space-y-3 text-body text-muted [&_li]:ml-5 [&_li]:list-disc [&_strong]:font-medium [&_strong]:text-ink [&_ul]:space-y-1.5">{children}</div>
  </section>
)

const LegalPage = ({ title, children }) => {
  usePageTitle(title)
  return (
    <div className="min-h-screen bg-canvas px-4 pb-20 pt-10 text-ink md:pt-16">
      <div className="mx-auto max-w-[680px]">
        <Link to="/" className={cx('inline-flex items-center gap-2 rounded-sm text-title font-semibold', focusRing)}>
          <span aria-hidden="true" className="logo-mark size-5" />
          Fuze
        </Link>
        <h1 className="mt-8 text-heading font-semibold tracking-[-0.01em]">{title}</h1>
        <p className="mt-1 text-small text-faint">Last changed 28 December 2026</p>
        {children}
      </div>
    </div>
  )
}

export function Privacy() {
  return (
    <LegalPage title="Privacy policy">
      <Section title="In short">
        <p>
          Fuze stores what you save so that you can find it again. It isn&apos;t sold, there are no ads, and other users
          can&apos;t see it. The person who runs Fuze can reach the database to fix problems. To read, search and answer, Fuze sends some of it to the services listed below.
        </p>
      </Section>
      <Section title="What Fuze stores">
        <ul>
          <li><strong>Your account:</strong> username, email address and a hash of your password. With Google sign-in, also the name, picture and account id that Google sends.</li>
          <li><strong>What you save:</strong> links, titles, notes, tags, the text of the pages, and for Instagram Reels the caption, what is said and what is written on screen. For YouTube videos, the description and the transcript or notes on what is said and shown; notes made from a public video may be reused for others who save it. If you turn on transcripts for phone saves in the extension, it opens the YouTube videos you saved in a background tab of your browser to read them. Video files are not kept.</li>
          <li><strong>What you make:</strong> projects, tasks, and your ratings of suggestions.</li>
          <li><strong>Your Gemini key,</strong> if you add one, encrypted.</li>
          <li><strong>Server logs:</strong> requests with their IP address and browser, to keep Fuze running and to stop abuse.</li>
        </ul>
      </Section>
      <Section title="The browser extension">
        <p>
          The extension reads a page&apos;s text only when you save that page with it, and sends the address, title and text to
          Fuze. That includes pages behind a login, so save those only if you want their text stored. The one exception is
          transcripts for phone saves, if you turn them on: see above.
        </p>
        <p>
          While you are signed in, it also sends the address, title and folder name of each new bookmark you make in Chrome,
          and removes it from Fuze when you delete it in Chrome. You can turn this off in the extension&apos;s options. Your
          older bookmarks are sent only if you import them.
        </p>
      </Section>
      <Section title="Who else handles it">
        <ul>
          <li><strong>Google Gemini</strong> gets page text, Reel videos, the links of YouTube videos, projects and your questions, to describe pages and write answers. On Google&apos;s free plan, Google may use this to improve its products, and people there may read it. See <Out href="https://ai.google.dev/gemini-api/terms">Google&apos;s terms</Out>. Don&apos;t save anything confidential.</li>
          <li><strong>Supabase</strong> hosts the database (in the United States) and handles Google sign-in.</li>
          <li><strong>Hugging Face, Northflank and Upstash</strong> run the servers, the video reader and the cache.</li>
          <li><strong>Jina AI and the Internet Archive</strong> get the address of a page that Fuze can&apos;t read by itself, to fetch its text.</li>
          <li><strong>Vercel</strong> hosts this website and counts page views without cookies. It gets the page&apos;s address without anything you saved or searched for.</li>
          <li><strong>Google Fonts</strong> delivers fonts, and sees your IP address.</li>
          <li><strong>GitHub</strong> keeps encrypted backups. <strong>Sentry</strong> may get a report when something breaks.</li>
        </ul>
        <p>Fuze also visits the pages you save, as any browser would. It doesn&apos;t tell them who saved them.</p>
      </Section>
      <Section title="On your device">
        <p>Fuze keeps you signed in with your browser&apos;s storage and a sign-in cookie. It uses no advertising or tracking cookies.</p>
      </Section>
      <Section title="Getting it out, and deleting it">
        <ul>
          <li>In Settings you can export everything as a file, or delete your account and all you saved, straight away.</li>
          <li>Encrypted backups are deleted after 30 days, and your data goes with them.</li>
          <li>If you used Google sign-in, the sign-in record (email, name and picture) stays until you ask for it to be removed.</li>
        </ul>
        <p>For that, or any question, write to <Contact />.</p>
      </Section>
      <Section title="Changes">
        <p>If this policy changes, the date at the top changes with it.</p>
      </Section>
    </LegalPage>
  )
}

export function Terms() {
  return (
    <LegalPage title="Terms of use">
      <Section title="What Fuze is">
        <p>Fuze is a free project run by one person. By using it you agree to these terms and to the <Link to="/privacy" className={linkClass}>privacy policy</Link>.</p>
      </Section>
      <Section title="Who can use it">
        <p>You must be at least 18, because the Google service that Fuze relies on requires it.</p>
      </Section>
      <Section title="What you save is yours">
        <p>
          You keep all rights to it. You let Fuze store and process it, only to run Fuze for you. Save only what you are
          allowed to keep a copy of, for your own use.
        </p>
      </Section>
      <Section title="Please don&apos;t">
        <ul>
          <li>Break the law with Fuze, or save material that is illegal to have.</li>
          <li>Try to get into other people&apos;s accounts, get around limits, or overload the service.</li>
          <li>Resell Fuze or use it to collect data in bulk.</li>
        </ul>
        <p>Accounts that do this can be limited or closed.</p>
      </Section>
      <Section title="AI can be wrong">
        <p>Summaries, translations, suggestions and answers are written by a model. Check the source before you rely on them.</p>
      </Section>
      <Section title="No guarantees">
        <p>
          Fuze comes as it is. It can be slow, have limits, lose data or stop, so export anything you can&apos;t afford to lose.
          As far as the law allows, its maker isn&apos;t liable for losses from using it.
        </p>
      </Section>
      <Section title="Contact">
        <p>Write to <Contact />.</p>
      </Section>
    </LegalPage>
  )
}
