import { useState, useEffect } from 'react'
import { Check, Download, ExternalLink } from 'lucide-react'
import { Button } from '../components/ui/Button'
import { buttonClass, cx, focusRing } from '../components/ui/classes'

const EXTENSION_REPO = 'https://github.com/Ujjwaljain16/BookmarkExtension'
const FOLDER = 'fuze-web-clipper'

const Code = ({ children }) => (
  <code className="rounded-sm bg-accent-wash px-1 py-0.5 font-mono text-[0.9em] text-ink">{children}</code>
)

const EXTRACT_STEPS = {
  windows: [
    <>Find <Code>fuze-web-clipper.zip</Code> in your Downloads folder.</>,
    <>Right-click it and choose <strong>Extract All…</strong></>,
    <>Keep the suggested location, for example <Code>C:\Users\YourName\Downloads\fuze-web-clipper</Code>, and click <strong>Extract</strong>.</>,
    <>You should now have a <Code>{FOLDER}</Code> folder with <Code>manifest.json</Code> inside.</>,
  ],
  mac: [
    <>Find <Code>fuze-web-clipper.zip</Code> in your Downloads folder.</>,
    <>Double-click it. It extracts next to the zip file.</>,
    <>You should now have a <Code>{FOLDER}</Code> folder with <Code>manifest.json</Code> inside.</>,
  ],
  linux: [
    <>Find <Code>fuze-web-clipper.zip</Code> in your Downloads folder.</>,
    <>Right-click it and choose <strong>Extract Here</strong>.</>,
    <>You should now have a <Code>{FOLDER}</Code> folder with <Code>manifest.json</Code> inside.</>,
  ],
}

const STEPS = [
  { title: 'Download the extension' },
  { title: 'Extract the zip file' },
  { title: 'Load it in Chrome' },
  { title: 'Sign in' },
]

const link = cx('rounded-sm font-medium text-accent underline', focusRing)

const ExtensionDownload = () => {
  const [downloadStep, setDownloadStep] = useState(1)
  const [osType, setOsType] = useState('windows')

  useEffect(() => {
    const userAgent = navigator.userAgent.toLowerCase()
    if (userAgent.includes('win')) {
      setOsType('windows')
    } else if (userAgent.includes('mac')) {
      setOsType('mac')
    } else {
      setOsType('linux')
    }
  }, [])

  const body = (step) => {
    if (step === 1) {
      return (
        <>
          <p>The package is under 1 MB. After it downloads you extract it and load it in Chrome.</p>
          <div className="mt-4 flex flex-wrap gap-2">
            <a
              href="/extension/fuze-web-clipper.zip"
              download="fuze-web-clipper.zip"
              onClick={() => {
                // Give the download a moment to start before moving on.
                setTimeout(() => setDownloadStep(2), 500)
              }}
              className={buttonClass({ variant: 'primary' })}
            >
              <Download aria-hidden="true" className="size-4" />
              Download the zip
            </a>
            <Button onClick={() => setDownloadStep(2)}>I&apos;ve downloaded it</Button>
          </div>
        </>
      )
    }
    if (step === 2) {
      return (
        <>
          <ol className="list-decimal space-y-1 pl-5">
            {EXTRACT_STEPS[osType].map((item, i) => <li key={i}>{item}</li>)}
          </ol>
          <Button className="mt-4" variant="primary" onClick={() => setDownloadStep(3)}>I&apos;ve extracted it</Button>
        </>
      )
    }
    if (step === 3) {
      return (
        <>
          <ol className="list-decimal space-y-1 pl-5">
            <li>Open <Code>chrome://extensions/</Code> in Chrome.</li>
            <li>Turn on <strong>Developer mode</strong> in the top-right corner.</li>
            <li>Click <strong>Load unpacked</strong>.</li>
            <li>Choose the <Code>{FOLDER}</Code> folder itself, the one that holds <Code>manifest.json</Code>, not a folder above it.</li>
          </ol>
          <div className="mt-4 flex flex-wrap gap-2">
            {/* Chrome doesn't let a web page open this address */}
            <Button onClick={() => navigator.clipboard?.writeText('chrome://extensions/')}>Copy the address</Button>
            <Button variant="primary" onClick={() => { localStorage.setItem('extension_installed', 'true'); setDownloadStep(4) }}>I&apos;ve loaded it</Button>
          </div>
        </>
      )
    }
    return (
      <>
        <p>There are two ways. The extension already knows Fuze&apos;s server, so there is nothing to configure.</p>
        <ul className="mt-2 list-disc space-y-1 pl-5">
          <li>Sign in on the Fuze website. The extension picks up the session by itself; if you were already signed in, reload the Fuze tab once.</li>
          <li>Or right-click the extension icon, choose <strong>Options</strong>, and sign in with your Fuze email and password.</li>
        </ul>
        <p className="mt-2">Once you&apos;re signed in, new Chrome bookmarks are saved to Fuze too. In Options you can turn that off, or import all your existing ones.</p>
        <Button className="mt-4" variant="primary" onClick={() => { window.location.href = '/login' }}>Log in to Fuze</Button>
      </>
    )
  }

  return (
    <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
      <div className="mx-auto max-w-[880px]">
        <header>
          <h1 className="text-heading font-semibold text-ink">Install the Chrome extension</h1>
          <p className="mt-1 text-body text-muted">Save the page you are on to Fuze in one click, without opening the app.</p>
        </header>

        <div className="mt-8 grid gap-10 lg:grid-cols-[minmax(0,1fr)_260px]">
          <ol className="border-t border-rule">
            {STEPS.map((step, i) => {
              const n = i + 1
              const isDone = downloadStep > n
              const isCurrent = downloadStep === n
              return (
                <li key={step.title} className="border-b border-rule py-5" aria-current={isCurrent ? 'step' : undefined}>
                  <div className="flex items-center gap-3">
                    <span
                      aria-hidden="true"
                      className={cx(
                        'flex size-6 shrink-0 items-center justify-center rounded-full text-meta font-semibold tabular-nums',
                        isDone ? 'bg-accent text-on-accent' : isCurrent ? 'border border-accent text-accent' : 'border border-rule-strong text-faint',
                      )}
                    >
                      {isDone ? <Check className="size-3.5" /> : n}
                    </span>
                    <h2 className={cx('text-body font-semibold', isCurrent || isDone ? 'text-ink' : 'text-faint')}>
                      {step.title}
                      {isDone && <span className="sr-only"> (done)</span>}
                    </h2>
                  </div>
                  {isCurrent && <div className="mt-3 pl-9 text-body text-muted">{body(n)}</div>}
                </li>
              )
            })}
          </ol>

          <aside className="space-y-8 text-small text-muted">
            <section>
              <h2 className="text-body font-semibold text-ink">If something goes wrong</h2>
              <dl className="mt-2 space-y-3">
                <div>
                  <dt className="font-medium text-ink">Chrome won&apos;t load it</dt>
                  <dd>Choose the folder that holds <Code>manifest.json</Code> directly, not a folder above it.</dd>
                </div>
                <div>
                  <dt className="font-medium text-ink">It can&apos;t reach Fuze</dt>
                  <dd>If you changed <strong>API server</strong> in its Options, click <strong>Use Fuze</strong> there.</dd>
                </div>
                <div>
                  <dt className="font-medium text-ink">Sign-in doesn&apos;t work</dt>
                  <dd>Sign in on the Fuze website and reload the tab, or sign in from the extension&apos;s Options. After updating from an older version, sign in once again.</dd>
                </div>
              </dl>
            </section>
            <section>
              <h2 className="text-body font-semibold text-ink">Install from source</h2>
              <p className="mt-1">Clone the repository and load its folder with Load unpacked.</p>
              <a href={EXTENSION_REPO} target="_blank" rel="noopener noreferrer" className={cx(link, 'mt-1 inline-flex items-center gap-1')}>
                The extension on GitHub <ExternalLink aria-hidden="true" className="size-3.5" />
              </a>
            </section>
            <a href="/dashboard" className={cx(link, 'inline-block')}>Back to the dashboard</a>
          </aside>
        </div>
      </div>
    </div>
  )
}

export default ExtensionDownload
