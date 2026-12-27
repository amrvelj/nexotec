// The account module's one door (ADR-161, KAN-636): signing in, the password
// reset and the invitation, and My account. Production code outside
// src/modules/account/ imports what it needs from here, never from a file
// inside; the router (App.tsx) lazy-loads the pages by path so each stays its
// own chunk, and tests may reach in to render what they test. A door never
// names a page (rule 4): the sign-in screen, the one screen the router loads
// with the app (KAN-233), comes through this door and so lives in components/.
// What the shell or several modules use is in src/shared/.
// architecture/module-boundaries.test.ts enforces it.
export { LoginPage } from './components/LoginPage'
// The frame of every screen without a session; a contact's document link (KAN-217) uses it too.
export { AuthScreen } from './components/AuthScreen'
// The Users screen shows a user's connected accounts to the manager (KAN-201).
export { ConnectedAccountsTable } from './components/ConnectedAccountsTable'
// The inbox: the desk page and the technician's phone (KAN-1179, aftersales) draw the same one.
export { NotificationInbox } from './components/NotificationInbox'
