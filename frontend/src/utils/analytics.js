/**
 * What Vercel's visitor counter may see: the page, never what is in it. A share arrives as
 * /share?url=...&text=..., and a Google sign-in comes back with its token after the #.
 */
export const pageOnly = (event) => {
  const url = new URL(event.url)
  const path = url.pathname.replace(/\/\d+(?=\/|$)/g, '/[id]')
  return { ...event, url: url.origin + path }
}
