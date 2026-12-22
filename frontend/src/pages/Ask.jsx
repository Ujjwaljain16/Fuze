import AskBookmarks from '../components/AskBookmarks'

const Ask = () => (
  <div className="page min-h-screen px-4 pb-16 pt-5 md:px-10 md:pt-8">
    <div className="mx-auto max-w-[760px]">
      <header>
        <h1 className="text-heading font-semibold tracking-[-0.01em] text-ink">Ask your bookmarks</h1>
        <p className="mt-1 text-small text-muted">Answers are written from pages you have saved and cite their sources.</p>
      </header>
      <div className="mt-6">
        <AskBookmarks />
      </div>
    </div>
  </div>
)

export default Ask
