import { useEffect, useRef } from 'react'
import { Link, useLocation, useNavigate } from 'react-router'
import { useAuth } from '../contexts/AuthContext'
import { useSidebar } from '../contexts/SidebarContext'
import {
  Bookmark,
  Compass,
  FolderOpen,
  LayoutGrid,
  LogOut,
  Menu,
  MessageSquareText,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Settings,
  X,
  Zap,
} from 'lucide-react'
import { IconButton } from './ui/Button'
import { cx, focusRing } from './ui/classes'

const NAVIGATION = [
  { name: 'Dashboard', href: '/dashboard', icon: LayoutGrid },
  { name: 'Bookmarks', href: '/bookmarks', icon: Bookmark },
  { name: 'Ask', href: '/ask', icon: MessageSquareText },
  { name: 'Projects', href: '/projects', icon: FolderOpen },
  { name: 'Recommendations', href: '/recommendations', icon: Compass },
  { name: 'Save content', href: '/save-content', icon: Plus },
]

const isActive = (pathname, href) => pathname === href || pathname.startsWith(`${href}/`)

function Brand({ compact = false }) {
  return (
    <Link to="/" className={cx('flex h-9 items-center gap-2 rounded-md px-2 text-ink', focusRing)} aria-label="Fuze home">
      <Zap aria-hidden="true" className="size-[18px] text-accent" strokeWidth={2.25} />
      {!compact && <span className="text-[17px] font-semibold tracking-[-0.01em]">Fuze</span>}
    </Link>
  )
}

function NavLinks({ pathname, compact, onNavigate }) {
  return (
    <ul className="flex flex-col gap-0.5">
      {NAVIGATION.map(({ name, href, icon }) => {
        const Icon = icon
        const active = isActive(pathname, href)
        return (
          <li key={href}>
            <Link
              to={href}
              onClick={onNavigate}
              aria-current={active ? 'page' : undefined}
              title={compact ? name : undefined}
              className={cx(
                'flex h-9 items-center gap-3 rounded-md px-2 text-body',
                compact && 'justify-center',
                active ? 'bg-accent-wash font-medium text-accent' : 'text-muted hover:bg-canvas hover:text-ink',
                focusRing,
              )}
            >
              <Icon aria-hidden="true" className="size-4 shrink-0" strokeWidth={2} />
              {compact ? <span className="sr-only">{name}</span> : name}
            </Link>
          </li>
        )
      })}
    </ul>
  )
}

function Account({ compact, onNavigate }) {
  const { user, logout } = useAuth()
  const navigate = useNavigate()
  const name = user?.username || user?.name || 'Account'
  const signOut = () => {
    logout()
    navigate('/login')
  }
  const linkClass = cx('flex h-8 items-center gap-2 rounded-md px-2 text-small text-muted hover:bg-canvas hover:text-ink', focusRing)

  if (compact) {
    return (
      <div className="flex flex-col items-center gap-1">
        <IconButton icon={Settings} label="Settings" onClick={() => navigate('/profile')} />
        <IconButton icon={LogOut} label="Log out" onClick={signOut} />
      </div>
    )
  }
  return (
    <div>
      <p className="truncate px-2 text-body font-medium text-ink" title={name}>{name}</p>
      <div className="mt-1 flex gap-1">
        <Link to="/profile" onClick={onNavigate} className={linkClass}>Settings</Link>
        <button type="button" onClick={signOut} className={linkClass}>Log out</button>
      </div>
    </div>
  )
}

/** Desktop: a fixed rail that can be narrowed to icons. Phone: a top bar with a menu button that opens a drawer. */
const Sidebar = ({ isMobile }) => {
  const { isAuthenticated } = useAuth()
  const { isOpen, isCollapsed, collapse, setOpen } = useSidebar()
  const { pathname } = useLocation()
  const menuButton = useRef(null)
  const closeButton = useRef(null)
  const wasOpen = useRef(false)

  useEffect(() => {
    if (!isMobile) return
    if (isOpen) closeButton.current?.focus()
    else if (wasOpen.current) menuButton.current?.focus()
    wasOpen.current = isOpen
    if (!isOpen) return
    const onKey = (e) => {
      if (e.key === 'Escape') setOpen(false)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [isMobile, isOpen, setOpen])

  if (!isAuthenticated) return null

  if (isMobile) {
    const close = () => setOpen(false)
    return (
      <>
        <header className="fixed inset-x-0 top-0 z-[1000] flex h-[52px] items-center gap-1 border-b border-rule bg-canvas px-2">
          <IconButton ref={menuButton} icon={Menu} label="Open menu" aria-expanded={isOpen} onClick={() => setOpen(true)} />
          <Brand />
        </header>
        {isOpen && (
          <>
            <div className="fixed inset-0 z-[1001] bg-black/40" onClick={close} aria-hidden="true" />
            <nav
              aria-label="Main"
              className="fixed inset-y-0 left-0 z-[1002] flex w-[280px] max-w-[85vw] flex-col border-r border-rule bg-rail px-3 py-3"
            >
              <div className="mb-4 flex items-center justify-between">
                <Brand />
                <IconButton ref={closeButton} icon={X} label="Close menu" onClick={close} />
              </div>
              <NavLinks pathname={pathname} onNavigate={close} />
              <div className="mt-auto border-t border-rule pt-3">
                <Account onNavigate={close} />
              </div>
            </nav>
          </>
        )}
      </>
    )
  }

  return (
    <nav
      aria-label="Main"
      className={cx(
        'sidebar fixed inset-y-0 left-0 z-[1002] flex flex-col border-r border-rule bg-rail py-4',
        isCollapsed ? 'w-16 items-center px-2' : 'w-[232px] px-3',
      )}
    >
      <div className={cx('mb-5 flex items-center', isCollapsed ? 'flex-col gap-2' : 'justify-between')}>
        <Brand compact={isCollapsed} />
        <IconButton
          icon={isCollapsed ? PanelLeftOpen : PanelLeftClose}
          label={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          size="sm"
          onClick={collapse}
        />
      </div>
      <NavLinks pathname={pathname} compact={isCollapsed} />
      <div className={cx('mt-auto border-t border-rule pt-3', isCollapsed && 'w-full')}>
        <Account compact={isCollapsed} />
      </div>
    </nav>
  )
}

export default Sidebar
