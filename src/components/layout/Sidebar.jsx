// ─── Sidebar & mobile navigation ─────────────────────────────────────────────
import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { NavLink, useLocation, useNavigate } from 'react-router-dom';
import {
  BookOpen, Brain, Compass, FileText, GraduationCap, Headphones, Home, Library, LogOut, Menu as MenuIcon, Moon,
  LayoutGrid, MessageCircleQuestion, Presentation, Search, Settings, Sparkles, Sun, User, WifiOff, X,
} from 'lucide-react';
import { useApp } from '../../context/AppContext';
import { initials } from '../../lib/format';
import { resolveTheme } from '../../lib/prefs';
import { Menu } from '../ui';
import Notifications from './Notifications';
import MoodPicker from './MoodPicker';
import QuickActions from './QuickActions';

export const NAV_ITEMS = [
  { to: '/', label: 'Home', icon: Home, end: true },
  { to: '/discover', label: 'Discover', icon: Compass },
  { to: '/library', label: 'Library', icon: Library },
  { to: '/ask', label: 'Ask library', icon: MessageCircleQuestion },
  { to: '/read', label: 'Read now', icon: BookOpen, dot: true },
  { to: '/audio', label: 'Audio Studio', icon: Headphones },
  { to: '/decks', label: 'Presentations', icon: Presentation },
  { to: '/research', label: 'Research', icon: Brain },
  { to: '/study', label: 'Study', icon: GraduationCap },
  { to: '/notes', label: 'Notebook', icon: FileText },
];

export default function Sidebar() {
  const { user, prefs, setPrefs, sidebarCollapsed: collapsed, toggleSidebar, setSearchOpen, auth, online, waiting, confirm } = useApp();
  const navigate = useNavigate();
  const dark = resolveTheme(prefs.theme) === 'dark';
  const { pathname } = useLocation();
  const nav = useRef(null);
  // the list scrolls on a short window: keep the open page's entry in view (scrolling the list only, never the page)
  useEffect(() => {
    const list = nav.current;
    const item = list?.querySelector('.active');
    if (!item) return;
    const a = item.getBoundingClientRect();
    const b = list.getBoundingClientRect();
    if (a.bottom > b.bottom) list.scrollTop += a.bottom - b.bottom + 6;
    else if (a.top < b.top) list.scrollTop -= b.top - a.top + 6;
  }, [pathname]);

  const signOut = async () => {
    if (await confirm({ title: 'Sign out?', message: `${waiting ? `${waiting} ${waiting === 1 ? 'change' : 'changes'} made offline ${waiting === 1 ? 'has' : 'have'} not been sent yet. They are kept here and sent when you sign in again on this device. ` : ''}Documents saved for offline reading stay on this device.`, confirmLabel: 'Sign out' })) {
      auth.logout();
      navigate('/login');
    }
  };

  return (
    <aside className={`sidebar ${collapsed ? 'collapsed' : ''}`} aria-label="Primary">
      <div className="sidebar-top">
        <NavLink to="/" className="brand" aria-label="ReadVibe home">
          <span className="brand-mark"><Sparkles size={14} /></span>
          {!collapsed && <span className="brand-name">read<em>vibe</em></span>}
        </NavLink>
        <button className="collapse-btn" onClick={toggleSidebar} aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'} title="Toggle sidebar ([)">
          <MenuIcon size={16} />
        </button>
      </div>

      <button className="sidebar-search" onClick={() => setSearchOpen(true)} title="Search (Ctrl+K)">
        <Search size={15} />
        {!collapsed && <><span>Search</span><kbd>Ctrl K</kbd></>}
      </button>

      {!collapsed && <div className="workspace-label">WORKSPACE</div>}
      <nav ref={nav} className="sidebar-nav" aria-label="Main navigation">
        {NAV_ITEMS.map(({ to, label, icon: Icon, end, dot }) => (
          <NavLink key={to} to={to} end={end} className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`} title={collapsed ? label : undefined}>
            <Icon size={18} />
            {!collapsed && <span>{label}</span>}
            {dot && !collapsed && <span className="live-dot" aria-hidden="true" />}
          </NavLink>
        ))}
      </nav>

      <div className="sidebar-bottom">
        {(!online || waiting > 0) && (
          <div className="offline-pill" role="status" title={online ? 'Changes made offline are being sent' : 'You are offline — saved documents still work'}>
            <WifiOff size={14} /> {!collapsed && [!online && 'Offline', waiting > 0 && `${waiting} to sync`].filter(Boolean).join(' · ')}
          </div>
        )}
        <div className="sidebar-row">
          <NavLink to="/settings" className={({ isActive }) => `nav-item ${isActive ? 'active' : ''}`} title={collapsed ? 'Settings' : undefined}>
            <Settings size={18} />
            {!collapsed && <span>Settings</span>}
          </NavLink>
          {!collapsed && <Notifications />}
        </div>

        <div className="profile-mini">
          {user?.avatar_url
            ? <img className="avatar" src={user.avatar_url} alt="" referrerPolicy="no-referrer" />
            : <div className="avatar" aria-hidden="true">{initials(user?.name)}</div>}
          {!collapsed && (
            <>
              <div className="profile-info">
                <strong>{user?.name || 'Reader'}</strong>
                <small>{user?.email || 'Personal space'}</small>
              </div>
              <Menu label="Account menu" trigger={<span className="icon-ghost sm">⋯</span>} align="up" items={[
                { label: 'Account settings', icon: User, onClick: () => navigate('/settings?tab=account') },
                '-',
                { label: 'Sign out', icon: LogOut, onClick: signOut, danger: true },
              ]} />
            </>
          )}
        </div>

        <MoodPicker collapsed={collapsed} />
        <button className="theme-switch" onClick={() => setPrefs({ theme: dark ? 'light' : 'dark' })}
          aria-label={`Switch to ${dark ? 'light' : 'dark'} mode`} title="Toggle theme">
          {dark ? <Moon size={15} /> : <Sun size={15} />}
          {!collapsed && (
            <>
              <span className="theme-label">{dark ? 'Dark mode' : 'Light mode'}</span>
              <span className={`switch ${dark ? 'on' : ''}`} aria-hidden="true"><i /></span>
            </>
          )}
        </button>
      </div>
    </aside>
  );
}

export function MobileNav() {
  const { setUploadOpen } = useApp();
  const [more, setMore] = useState(false);
  const { pathname } = useLocation();
  useEffect(() => { setMore(false); }, [pathname]);
  useEffect(() => {
    if (!more) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setMore(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [more]);
  const tab = ({ to, label, icon: Icon, end }) => (
    <NavLink key={to} to={to} end={end} className={({ isActive }) => (isActive ? 'active' : '')}>
      <Icon size={22} />
      <span>{label}</span>
    </NavLink>
  );
  // Sections that have no tab of their own live under More, so every desktop feature is reachable on a phone.
  const inTabs = ['/', '/discover', '/audio', '/library'];
  const moreActive = !inTabs.some((p) => (p === '/' ? pathname === '/' : pathname.startsWith(p)));
  const sections = [...NAV_ITEMS, { to: '/settings', label: 'Settings', icon: Settings }];
  return (
    <>
      <nav className="mobile-nav" aria-label="Mobile navigation">
        {tab({ to: '/', label: 'Today', icon: Home, end: true })}
        {tab({ to: '/discover', label: 'Discover', icon: Compass })}
        <button type="button" className="nav-create" onClick={() => setUploadOpen(true)} aria-label="Create — upload a document">
          <Sparkles size={22} />
          <span>Create</span>
        </button>
        {tab({ to: '/audio', label: 'Audio', icon: Headphones })}
        {tab({ to: '/library', label: 'Library', icon: Library })}
        <button type="button" className={`nav-more${moreActive || more ? ' active' : ''}`} onClick={() => setMore((v) => !v)} aria-expanded={more} aria-haspopup="dialog" aria-label="More sections">
          <LayoutGrid size={22} />
          <span>More</span>
        </button>
      </nav>
      {more && createPortal(
        <div className="more-scrim" onClick={() => setMore(false)}>
          <div className="more-sheet" role="dialog" aria-label="All sections" onClick={(e) => e.stopPropagation()}>
            <i className="more-grip" />
            <header><strong>All sections</strong><button type="button" onClick={() => setMore(false)} aria-label="Close"><X size={18} /></button></header>
            <div className="more-grid">
              {sections.map(({ to, label, icon: Icon, end }) => (
                <NavLink key={to} to={to} end={end} className={({ isActive }) => (isActive ? 'active' : '')} onClick={() => setMore(false)}>
                  <span><Icon size={22} /></span>
                  {label}
                </NavLink>
              ))}
            </div>
          </div>
        </div>,
        document.body,
      )}
    </>
  );
}

export function MobileHeader() {
  const { setSearchOpen, user } = useApp();
  return (
    <header className="mobile-header">
      <NavLink to="/" className="brand" aria-label="ReadVibe home">
        <span className="brand-mark"><Sparkles size={13} /></span>
        <span className="brand-name">read<em>vibe</em></span>
      </NavLink>
      <div className="mobile-header-actions">
        <button className="icon-ghost" onClick={() => setSearchOpen(true)} aria-label="Search"><Search size={18} /></button>
        <QuickActions inline />
        <MoodPicker iconOnly placement="down" />
        <Notifications />
        <NavLink to="/settings" className="mobile-avatar" aria-label="Profile and settings">
          {user?.avatar_url ? <img src={user.avatar_url} alt="" referrerPolicy="no-referrer" /> : initials(user?.name)}
        </NavLink>
      </div>
    </header>
  );
}
