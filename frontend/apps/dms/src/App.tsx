import { BrowserRouter, Navigate, Outlet, Route, Routes } from 'react-router-dom'
import { AuthProvider } from './auth/AuthContext'
import { CommissioningBounds } from './shared/commissioning/CommissioningBounds'
import { CommissioningProvider } from './shared/commissioning/CommissioningProvider'
import { ProtectedRoute, STATUS_PATH } from './shared/routes/ProtectedRoute'
import { RequireEntitlement } from './shared/routes/RequireEntitlement'
import { RequireModuleRead } from './shared/routes/RequireModuleRead'
import { RequireBetriebsAdmin } from './shared/routes/RequireBetriebsAdmin'
import { MovedAddress } from './shared/routes/MovedAddress'
import { SettingsAreaAddress } from './shared/routes/SettingsAreaAddress'
import { DmsShell } from './layout/DmsShell'
import { PhoneLayout } from './layout/PhoneLayout'
import { PhoneStart } from './shared/PhoneStart'
import { LoginPage } from './modules/account'
import { lazyPage } from './layout/lazyPage'
import { RouteSuspense } from './layout/RouteSuspense'
import { LEGAL_PRIVACY_PATH, LEGAL_TERMS_PATH } from './config/legalPages'

// KAN-233: the sign-in screen, the session guard and the shell stay in the
// entry chunk, so signing in never waits on a chunk fetch; every other screen
// is fetched when its route is first opened.
const PasswordResetRequestPage = lazyPage(() => import('./modules/account/pages/PasswordResetRequestPage'), 'PasswordResetRequestPage', [])
const PasswordResetConfirmPage = lazyPage(() => import('./modules/account/pages/PasswordResetConfirmPage'), 'PasswordResetConfirmPage', [])
const InvitationAcceptPage = lazyPage(() => import('./modules/account/pages/InvitationAcceptPage'), 'InvitationAcceptPage', [])
const DocumentLinkPage = lazyPage(() => import('./modules/account/pages/DocumentLinkPage'), 'DocumentLinkPage', [])
const TermsOfUsePage = lazyPage(() => import('./modules/account/pages/TermsOfUsePage'), 'TermsOfUsePage', [])
const PrivacyPolicyPage = lazyPage(() => import('./modules/account/pages/PrivacyPolicyPage'), 'PrivacyPolicyPage', [])
const AccountSecurityPage = lazyPage(() => import('./modules/account/pages/AccountSecurityPage'), 'AccountSecurityPage', ['account'])
const AccountConnectedAccountsPage = lazyPage(() => import('./modules/account/pages/AccountConnectedAccountsPage'), 'AccountConnectedAccountsPage', ['account'])
const AccountMailboxPage = lazyPage(() => import('./modules/account/pages/AccountMailboxPage'), 'AccountMailboxPage', ['account', 'admin'])
const AccountLayout = lazyPage(() => import('./modules/account/pages/AccountLayout'), 'AccountLayout', ['account'])
const AccountProfilePage = lazyPage(() => import('./modules/account/pages/AccountProfilePage'), 'AccountProfilePage', ['account'])
const AccountSignaturePage = lazyPage(() => import('./modules/account/pages/AccountSignaturePage'), 'AccountSignaturePage', ['account'])
const AccountNotificationsPage = lazyPage(() => import('./modules/account/pages/AccountNotificationsPage'), 'AccountNotificationsPage', ['account'])
const NotificationsPage = lazyPage(() => import('./modules/account/pages/NotificationsPage'), 'NotificationsPage', [])
const DashboardPage = lazyPage(() => import('./modules/dashboard/pages/DashboardPage'), 'DashboardPage', [])
const ContactsListPage = lazyPage(() => import('./modules/contact/pages/ContactsListPage'), 'ContactsListPage', ['sales'])
const ContactCreatePage = lazyPage(() => import('./modules/contact/pages/ContactCreatePage'), 'ContactCreatePage', ['sales'])
const ContactDetailPage = lazyPage(() => import('./modules/contact/pages/ContactDetailPage'), 'ContactDetailPage', ['sales', 'parts'])
const CatalogueBrowsePage = lazyPage(() => import('./modules/vehicle/pages/CatalogueBrowsePage'), 'CatalogueBrowsePage', ['sales'])
const ReferenceDataPage = lazyPage(() => import('./modules/admin/pages/ReferenceDataPage'), 'ReferenceDataPage', ['admin'])
const AllDealershipsPage = lazyPage(() => import('./modules/admin/pages/AllDealershipsPage'), 'AllDealershipsPage', ['admin'])
const AccountRecoveryPage = lazyPage(() => import('./modules/admin/pages/AccountRecoveryPage'), 'AccountRecoveryPage', ['account', 'admin'])
const TranslationsPage = lazyPage(() => import('./modules/admin/pages/TranslationsPage'), 'TranslationsPage', ['sales', 'admin'])
const OnboardingPage = lazyPage(() => import('./modules/admin/pages/OnboardingPage'), 'OnboardingPage', ['admin'])
const UsersListPage = lazyPage(() => import('./modules/admin/pages/UsersListPage'), 'UsersListPage', ['account', 'admin'])
const BusinessAddressPage = lazyPage(() => import('./modules/admin/pages/administration/BusinessAddressPage'), 'BusinessAddressPage', ['admin'])
const LocationsListPage = lazyPage(() => import('./modules/admin/pages/LocationsListPage'), 'LocationsListPage', ['admin'])
const UserDetailPage = lazyPage(() => import('./modules/admin/pages/UserDetailPage'), 'UserDetailPage', ['account', 'admin'])
const LocationDetailPage = lazyPage(() => import('./modules/admin/pages/LocationDetailPage'), 'LocationDetailPage', ['admin'])
const BrandingPage = lazyPage(() => import('./modules/admin/pages/BrandingPage'), 'BrandingPage', ['admin'])
const PublishingPage = lazyPage(() => import('./modules/admin/pages/PublishingPage'), 'PublishingPage', ['admin'])
const StockSettingsPage = lazyPage(() => import('./modules/admin/pages/StockSettingsPage'), 'StockSettingsPage', ['admin'])
const ValuationSettingsPage = lazyPage(() => import('./modules/admin/pages/ValuationSettingsPage'), 'ValuationSettingsPage', ['admin'])
const LetterheadPage = lazyPage(() => import('./modules/admin/pages/LetterheadPage'), 'LetterheadPage', ['admin'])
const StandardTextsPage = lazyPage(() => import('./modules/admin/pages/StandardTextsPage'), 'StandardTextsPage', ['admin'])
const AiAdministrationPage = lazyPage(() => import('./modules/admin/pages/AiAdministrationPage'), 'AiAdministrationPage', ['sales', 'admin'])
const MailAdministrationPage = lazyPage(() => import('./modules/admin/pages/MailAdministrationPage'), 'MailAdministrationPage', ['admin'])
const MailLinkCallbackPage = lazyPage(() => import('./modules/admin/pages/MailLinkCallbackPage'), 'MailLinkCallbackPage', ['admin'])
const BusinessProfileLinkCallbackPage = lazyPage(() => import('./modules/admin/pages/BusinessProfileLinkCallbackPage'), 'BusinessProfileLinkCallbackPage', ['admin'])
const NumberRangesPage = lazyPage(() => import('./modules/admin/pages/NumberRangesPage'), 'NumberRangesPage', ['admin'])
const LabourRatesPage = lazyPage(() => import('./modules/admin/pages/LabourRatesPage'), 'LabourRatesPage', ['admin'])
const PlannerResourcesPage = lazyPage(() => import('./modules/admin/pages/PlannerResourcesPage'), 'PlannerResourcesPage', ['admin'])
const TimePage = lazyPage(() => import('./modules/worktime/pages/TimePage'), 'TimePage', ['worktime'])
const PhoneTimePage = lazyPage(() => import('./modules/worktime/pages/PhoneTimePage'), 'PhoneTimePage', ['worktime'])
const PlannerDayPage = lazyPage(() => import('./modules/planning/pages/PlannerDayPage'), 'PlannerDayPage', ['workshop'])
const ServicePackagesPage = lazyPage(() => import('./modules/admin/pages/ServicePackagesPage'), 'ServicePackagesPage', ['admin'])
const AdvancedPage = lazyPage(() => import('./modules/admin/pages/administration/AdvancedPage'), 'AdvancedPage', ['admin'])
const AdvancedSectionLayout = lazyPage(() => import('./modules/admin/pages/administration/AdvancedSectionLayout'), 'AdvancedSectionLayout', ['admin'])
const CompanyDataPage = lazyPage(() => import('./modules/admin/pages/administration/CompanyDataPage'), 'CompanyDataPage', ['admin'])
const SecurityPage = lazyPage(() => import('./modules/admin/pages/administration/SecurityPage'), 'SecurityPage', ['admin'])
const BaseValuesPage = lazyPage(() => import('./modules/admin/pages/administration/BaseValuesPage'), 'BaseValuesPage', [])
const AdministrationMenuLayout = lazyPage(() => import('./modules/admin/pages/administration/AdministrationMenuLayout'), 'AdministrationMenuLayout', [])
const ArticleGroupsPage = lazyPage(() => import('./modules/admin/pages/workshop/ArticleGroupsPage'), 'ArticleGroupsPage', ['admin'])
const PartsSettingsPage = lazyPage(() => import('./modules/admin/pages/workshop/PartsSettingsPage'), 'PartsSettingsPage', ['admin'])
const SetupChecklistPage = lazyPage(() => import('./modules/admin/pages/SetupChecklistPage'), 'SetupChecklistPage', [])
const LegalAcceptancePage = lazyPage(() => import('./modules/admin/pages/LegalAcceptancePage'), 'LegalAcceptancePage', [])
const SetupInProgressPage = lazyPage(() => import('./modules/admin/pages/SetupInProgressPage'), 'SetupInProgressPage', [])
const PlatformLegalDocumentsPage = lazyPage(() => import('./modules/admin/pages/PlatformLegalDocumentsPage'), 'PlatformLegalDocumentsPage', [])
const StatusPage = lazyPage(() => import('./modules/admin/pages/StatusPage'), 'StatusPage', ['admin'])
const PlatformStatusPage = lazyPage(() => import('./modules/admin/pages/PlatformStatusPage'), 'PlatformStatusPage', [])
const SupportSessionLogPage = lazyPage(() => import('./modules/admin/pages/SupportSessionLogPage'), 'SupportSessionLogPage', ['admin'])
const PlatformUsersPage = lazyPage(() => import('./modules/admin/pages/PlatformUsersPage'), 'PlatformUsersPage', ['admin'])
const WorkingTimePage = lazyPage(() => import('./modules/admin/pages/WorkingTimePage'), 'WorkingTimePage', ['admin'])
const ReadAccessPage = lazyPage(() => import('./modules/admin/pages/ReadAccessPage'), 'ReadAccessPage', ['admin'])
const ContactGroupsPage = lazyPage(() => import('./modules/admin/pages/ContactGroupsPage'), 'ContactGroupsPage', [])
const DataExportPage = lazyPage(() => import('./modules/admin/pages/DataExportPage'), 'DataExportPage', ['admin'])
const PlatformOffboardingPage = lazyPage(() => import('./modules/admin/pages/PlatformOffboardingPage'), 'PlatformOffboardingPage', ['admin'])
const AdministrationIntegrationsPage = lazyPage(() => import('./modules/admin/pages/IntegrationsPage'), 'AdministrationIntegrationsPage', ['admin'])
const PlatformProvidersPage = lazyPage(() => import('./modules/admin/pages/IntegrationsPage'), 'PlatformProvidersPage', ['admin'])
const IntegrationsRedirect = lazyPage(() => import('./modules/admin/pages/IntegrationsPage'), 'IntegrationsRedirect', ['admin'])
const VehiclesListPage = lazyPage(() => import('./modules/vehicle/pages/VehiclesListPage'), 'VehiclesListPage', [])
const VehicleDetailPage = lazyPage(() => import('./modules/vehicle/pages/VehicleDetailPage'), 'VehicleDetailPage', ['sales', 'parts'])
const StockListPage = lazyPage(() => import('./modules/stock/pages/StockListPage'), 'StockListPage', ['sales'])
const StockDetailPage = lazyPage(() => import('./modules/stock/pages/StockDetailPage'), 'StockDetailPage', ['sales'])
const SalesListPage = lazyPage(() => import('./modules/sales/pages/SalesListPage'), 'SalesListPage', ['sales'])
const OfferCreateRedirectPage = lazyPage(() => import('./modules/sales/pages/OfferDetailPage'), 'OfferCreateRedirectPage', ['sales', 'parts'])
const OfferDetailPage = lazyPage(() => import('./modules/sales/pages/OfferDetailPage'), 'OfferDetailPage', ['sales', 'parts'])
const ContractDetailPage = lazyPage(() => import('./modules/sales/pages/ContractDetailPage'), 'ContractDetailPage', ['sales', 'parts'])
const HandoverTrialPage = lazyPage(() => import('./modules/sales/pages/HandoverTrialPage'), 'HandoverTrialPage', ['sales'])
const ValuationsListPage = lazyPage(() => import('./modules/valuation/pages/ValuationsListPage'), 'ValuationsListPage', ['sales'])
const ValuationCreatePage = lazyPage(() => import('./modules/valuation/pages/ValuationCreatePage'), 'ValuationCreatePage', ['sales'])
const ValuationDetailPage = lazyPage(() => import('./modules/valuation/pages/ValuationDetailPage'), 'ValuationDetailPage', ['sales', 'parts'])
const PartsLayout = lazyPage(() => import('./modules/parts/pages/PartsLayout'), 'PartsLayout', ['parts'])
const PartsIndexRedirect = lazyPage(() => import('./modules/parts/pages/PartsIndexRedirect'), 'PartsIndexRedirect', ['parts'])
const ArticlesListPage = lazyPage(() => import('./modules/parts/pages/ArticlesListPage'), 'ArticlesListPage', ['parts'])
const ArticleDetailPage = lazyPage(() => import('./modules/parts/pages/ArticleDetailPage'), 'ArticleDetailPage', ['parts'])
const SuppliersListPage = lazyPage(() => import('./modules/parts/pages/SuppliersListPage'), 'SuppliersListPage', ['parts'])
const SupplierDetailPage = lazyPage(() => import('./modules/parts/pages/SupplierDetailPage'), 'SupplierDetailPage', ['parts'])
const WithoutOrderListPage = lazyPage(() => import('./modules/parts/pages/WithoutOrderListPage'), 'WithoutOrderListPage', ['parts'])
const ServiceOrdersListPage = lazyPage(() => import('./modules/aftersales/pages/ServiceOrdersListPage'), 'ServiceOrdersListPage', ['sales', 'workshop'])
const ServiceOrderDetailPage = lazyPage(() => import('./modules/aftersales/pages/ServiceOrderDetailPage'), 'ServiceOrderDetailPage', ['sales', 'workshop'])
const ServiceOrderClosingPage = lazyPage(() => import('./modules/aftersales/pages/ServiceOrderClosingPage'), 'ServiceOrderClosingPage', ['sales', 'workshop'])
const WorkshopMyDayPage = lazyPage(() => import('./modules/aftersales/pages/WorkshopMyDayPage'), 'WorkshopMyDayPage', ['workshop', 'worktime'])
const WorkshopJobPage = lazyPage(() => import('./modules/aftersales/pages/WorkshopJobPage'), 'WorkshopJobPage', ['workshop'])
const WorkshopNotificationsPage = lazyPage(
  () => import('./modules/aftersales/pages/WorkshopNotificationsPage'),
  'WorkshopNotificationsPage',
  ['workshop'],
)

function ProtectedLayout() {
  return (
    <ProtectedRoute>
      <DmsShell>
        <CommissioningBounds>
          <RouteSuspense fill={false}>
            <Outlet />
          </RouteSuspense>
        </CommissioningBounds>
      </DmsShell>
    </ProtectedRoute>
  )
}


export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        {/* KAN-914: the customer's Betrieb a Nexotec employee has open, over every signed-in screen. */}
        <CommissioningProvider>
        {/* Screens outside the shell (the e-mail links' landing pages). Inside
            it, ProtectedLayout's own boundary keeps the shell on screen. */}
        <RouteSuspense fill>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            {/* KAN-196: the e-mail links (reset, invitation) land here, outside the shell. */}
            <Route path="/password-reset" element={<PasswordResetRequestPage />} />
            <Route path="/password-reset/confirm" element={<PasswordResetConfirmPage />} />
            <Route path="/invitations/accept" element={<InvitationAcceptPage />} />
            {/* KAN-217 PR-4: a contact's secure document link, `/d?lang=…#<token>` — no session. */}
            <Route path="/d" element={<DocumentLinkPage />} />
            {/* KAN-452: the public Terms of Use and Privacy Policy Google's Places
                API policies require — no session, outside the shell, for everyone. */}
            <Route path={LEGAL_TERMS_PATH} element={<TermsOfUsePage />} />
            <Route path={LEGAL_PRIVACY_PATH} element={<PrivacyPolicyPage />} />
            <Route element={<ProtectedLayout />}>
              <Route path="/" element={<PhoneStart><DashboardPage /></PhoneStart>} />
              {/* KAN-201: My account — one route per tab. */}
              <Route path="/account" element={<AccountLayout />}>
                <Route index element={<Navigate to="/account/profile" replace />} />
                <Route path="profile" element={<AccountProfilePage />} />
                <Route path="security" element={<AccountSecurityPage />} />
                <Route path="connected-accounts" element={<AccountConnectedAccountsPage />} />
                {/* KAN-215: the user's own mailbox for contact mail. */}
                <Route path="mailbox" element={<AccountMailboxPage />} />
                <Route path="signature" element={<AccountSignaturePage />} />
                {/* KAN-216: the user's own notification preferences and this device's push. */}
                <Route path="notifications" element={<AccountNotificationsPage />} />
              </Route>
              {/* KAN-216 (FR-A-50): the inbox — the bell in the sidebar opens it. */}
              <Route path="/notifications" element={<NotificationsPage />} />
              {/* KAN-1873: «Zeit» — everybody's own; notifications link to /time?absence=<id>. */}
              <Route path="/time" element={<TimePage />} />
              <Route path="/contacts" element={<ContactsListPage />} />
              <Route path="/contacts/new" element={<ContactCreatePage />} />
              <Route path="/contacts/:id" element={<ContactDetailPage />} />
              <Route path="/catalogue" element={<CatalogueBrowsePage />} />
              {/* C-B (KAN-40): the mapping-gap queue moved into /catalogue as a tab.
                  Kept as a redirect so existing deep links don't 404. */}
              <Route
                path="/vehicle-mdm/mapping-gaps"
                element={<Navigate to="/catalogue?tab=mapping-gaps" replace />}
              />
              {/* KAN-910 (D-A-45, D-A-46): «Verwaltung» is the Betriebs-Admin's and platform staff's;
                  anyone else opening one of its addresses sees the refusal page, not the screen.
                  Presentation only: every endpoint keeps its own matrix row (FR-A-59). */}
              <Route element={<RequireBetriebsAdmin />}>
                {/* KAN-910 (Dealer Administration, revision 1.3): a menu of Verwaltung is one layout,
                    one address per tab (ADR-266; the table: shared/administrationMenus.ts). */}
                <Route path="/administration/business" element={<AdministrationMenuLayout />}>
                  <Route index element={<MovedAddress to="/administration/business/company" />} />
                  {/* KAN-203: where the Betrieb is reached; its legal data are Erweitert › Firmendaten. */}
                  <Route path="company" element={<BusinessAddressPage />} />
                  <Route path="locations" element={<LocationsListPage />} />
                  <Route path="locations/:locationId" element={<LocationDetailPage />} />
                  {/* KAN-200: manager-only at the API. */}
                  <Route path="users" element={<UsersListPage />} />
                  <Route path="users/:userId" element={<UserDetailPage />} />
                  {/* KAN-1872: fixed breaks and pattern templates; manager-only at the API. */}
                  <Route path="working-time" element={<WorkingTimePage />} />
                  {/* KAN-872 (ADR-348): what each role may read here; manager-only at the API. */}
                  <Route path="read-access" element={<ReadAccessPage />} />
                  <Route path="contact-groups" element={<ContactGroupsPage />} />
                  {/* KAN-208: any role reads; writes per category. */}
                  <Route path="texts" element={<StandardTextsPage />} />
                </Route>
                <Route path="/administration/sales" element={<AdministrationMenuLayout />}>
                  <Route index element={<MovedAddress to="/administration/sales/publishing" />} />
                  <Route path="publishing" element={<PublishingPage />} />
                  {/* KAN-1628: the ageing hints; the Betriebs-Admin's, like every Verwaltung screen. */}
                  <Route path="stock" element={<StockSettingsPage />} />
                  {/* KAN-1435: the Betrieb's own deductions. */}
                  <Route path="valuations" element={<ValuationSettingsPage />} />
                </Route>
                <Route path="/administration/workshop" element={<AdministrationMenuLayout />}>
                  <Route index element={<MovedAddress to="/administration/workshop/labour-rates" />} />
                  <Route path="labour-rates" element={<LabourRatesPage />} />
                  <Route path="service-catalogue" element={<ServicePackagesPage />} />
                  <Route path="planner-resources" element={<PlannerResourcesPage />} />
                  {/* KAN-963: Parts' settings (slice 2, section 5; ruling 203). */}
                  <Route path="article-groups" element={<ArticleGroupsPage />} />
                  <Route path="parts" element={<PartsSettingsPage />} />
                </Route>
                {/* «Erweitert» (criteria 21 to 24): the overview and one page per section, in the
                    order of its cards. */}
                <Route path="/administration/advanced">
                  <Route index element={<AdvancedPage />} />
                  <Route element={<AdvancedSectionLayout />}>
                    {/* KAN-214 — the setup checklist and «Betrieb aktivieren» (D-A-21, FR-A-34). */}
                    <Route path="setup" element={<SetupChecklistPage />} />
                    <Route path="company-data" element={<CompanyDataPage />} />
                    <Route path="security" element={<SecurityPage />} />
                    <Route path="number-ranges" element={<NumberRangesPage />} />
                    <Route path="export" element={<DataExportPage />} />
                    {/* KAN-221 PR-6 — the manager's log (FR-A-15). */}
                    <Route path="support-sessions" element={<SupportSessionLogPage />} />
                    <Route path="branding" element={<BrandingPage />} />
                    <Route path="letterhead" element={<LetterheadPage />} />
                    {/* KAN-222 (A-RULE-0): the dealer's integrations; the platform's view is /platform/providers. */}
                    <Route path="integrations" element={<AdministrationIntegrationsPage />} />
                    {/* KAN-215: the Betrieb's shared mailbox. */}
                    <Route path="mail" element={<MailAdministrationPage />} />
                    {/* KAN-227: the AI connection in use and the prompts. */}
                    <Route path="ai" element={<AiAdministrationPage />} />
                    <Route path="base-values" element={<BaseValuesPage />} />
                  </Route>
                </Route>
                {/* The addresses these screens had as entries of their own redirect for good (FR-A-57). */}
                <Route path="/administration/locations" element={<MovedAddress to="/administration/business/locations" />} />
                <Route path="/administration/locations/:locationId" element={<MovedAddress to="/administration/business/locations/:locationId" />} />
                <Route path="/administration/users" element={<MovedAddress to="/administration/business/users" />} />
                <Route path="/administration/contact-groups" element={<MovedAddress to="/administration/business/contact-groups" />} />
                <Route path="/administration/texts" element={<MovedAddress to="/administration/business/texts" />} />
                <Route path="/administration/publishing" element={<MovedAddress to="/administration/sales/publishing" />} />
                <Route path="/administration/labour-rates" element={<MovedAddress to="/administration/workshop/labour-rates" />} />
                <Route path="/administration/planner-resources" element={<MovedAddress to="/administration/workshop/planner-resources" />} />
                <Route path="/administration/service-catalogue" element={<MovedAddress to="/administration/workshop/service-catalogue" />} />
                <Route path="/administration/setup" element={<MovedAddress to="/administration/advanced/setup" />} />
                <Route path="/administration/number-ranges" element={<MovedAddress to="/administration/advanced/number-ranges" />} />
                <Route path="/administration/export" element={<MovedAddress to="/administration/advanced/export" />} />
                <Route path="/administration/support-sessions" element={<MovedAddress to="/administration/advanced/support-sessions" />} />
                <Route path="/administration/branding" element={<MovedAddress to="/administration/advanced/branding" />} />
                <Route path="/administration/letterhead" element={<MovedAddress to="/administration/advanced/letterhead" />} />
                <Route path="/administration/integrations" element={<MovedAddress to="/administration/advanced/integrations" />} />
                <Route path="/administration/mail" element={<MovedAddress to="/administration/advanced/mail" />} />
                <Route path="/administration/ai" element={<MovedAddress to="/administration/advanced/ai" />} />
                {/* The generic settings screen is gone (D-A-48): its area names the screen its values stand
                    on, and the setup checklist's links keep that form (KAN-805 PR-3). */}
                <Route path="/administration/settings" element={<MovedAddress to="/administration/advanced" />} />
                <Route path="/administration/settings/:area" element={<SettingsAreaAddress />} />
              </Route>
              {/* KAN-215, KAN-776: where the provider sends the browser back — the redirect URIs
                  registered with Microsoft and Google, so their addresses never change. */}
              <Route path="/mail-link/callback" element={<MailLinkCallbackPage />} />
              <Route path="/business-profile-link/callback" element={<BusinessProfileLinkCallbackPage />} />
              {/* KAN-214 — the re-acceptance of a new ToS / DPA version (FR-A-39), and what a
                  colleague sees while the Betrieb is being set up. */}
              <Route path="/administration/legal-acceptance" element={<LegalAcceptancePage />} />
              <Route path="/setup-in-progress" element={<SetupInProgressPage />} />
              {/* KAN-910 (criterion 31): the menus of «Nexotec», platform staff's group — the same layout
                  as Verwaltung's, outside its guard: each screen says itself whom the API refuses. */}
              <Route path="/platform/dealerships" element={<AdministrationMenuLayout />}>
                <Route index element={<MovedAddress to="/platform/dealerships/all" />} />
                {/* KAN-914 — D-A-47: every Betrieb, and «Verwaltung öffnen». */}
                <Route path="all" element={<AllDealershipsPage />} />
                {/* KAN-210 — D-A-06, FR-A-24/25. */}
                <Route path="onboarding" element={<OnboardingPage />} />
                <Route path="offboarding" element={<PlatformOffboardingPage />} />
                {/* KAN-202 — platform staff's account recovery (FR-AU-25…27). */}
                <Route path="account-recovery" element={<AccountRecoveryPage />} />
              </Route>
              <Route path="/platform/content" element={<AdministrationMenuLayout />}>
                <Route index element={<MovedAddress to="/platform/content/translations" />} />
                {/* KAN-209 — D-A-23. */}
                <Route path="translations" element={<TranslationsPage />} />
                {/* KAN-471: every role reads the reference lists, platform staff write. */}
                <Route path="reference" element={<ReferenceDataPage />} />
                {/* KAN-214 — FR-A-39. */}
                <Route path="legal-documents" element={<PlatformLegalDocumentsPage />} />
              </Route>
              {/* The addresses these screens had as entries of their own redirect for good (FR-A-57). */}
              <Route path="/administration/account-recovery" element={<MovedAddress to="/platform/dealerships/account-recovery" />} />
              <Route path="/platform/onboarding" element={<MovedAddress to="/platform/dealerships/onboarding" />} />
              <Route path="/platform/offboarding" element={<MovedAddress to="/platform/dealerships/offboarding" />} />
              <Route path="/platform/translations" element={<MovedAddress to="/platform/content/translations" />} />
              <Route path="/platform/legal-documents" element={<MovedAddress to="/platform/content/legal-documents" />} />
              <Route path="/settings/reference" element={<MovedAddress to="/platform/content/reference" />} />
              {/* KAN-223 — the Betrieb's status page (D-A-38, every role reads; since KAN-910 in the
                  account menu, not in Verwaltung — its old address redirects) and Platform
                  Administration › Nexotec status (staff write the incidents). */}
              <Route path={STATUS_PATH} element={<StatusPage />} />
              <Route path="/administration/status" element={<MovedAddress to={STATUS_PATH} />} />
              <Route path="/platform/status" element={<PlatformStatusPage />} />
              {/* KAN-221 PR-6 — Platform Administration › Platform users (ADR-188). */}
              <Route path="/platform/users" element={<PlatformUsersPage />} />
              <Route path="/platform/providers" element={<PlatformProvidersPage />} />
              <Route path="/integrations" element={<IntegrationsRedirect />} />
              <Route path="/vehicles" element={<VehiclesListPage />} />
              <Route path="/vehicles/:id" element={<VehicleDetailPage />} />
              {/* KAN-198 (D-A-04, D-A-10): stock, sales and valuations belong to the
                  `sales` entitlement — a workshop without it never reaches them. */}
              <Route element={<RequireEntitlement module="sales" />}>
                {/* KAN-872 (ADR-348): within the licence, the Betrieb's reading rights per role. */}
                <Route element={<RequireModuleRead screen="/stock" />}>
                  <Route path="/stock" element={<StockListPage />} />
                  <Route path="/stock/:id" element={<StockDetailPage />} />
                </Route>
                <Route element={<RequireModuleRead screen="/sales" />}>
                  <Route path="/sales" element={<SalesListPage />} />
                  <Route path="/sales/offers/new" element={<OfferCreateRedirectPage />} />
                  <Route path="/sales/offers/:id" element={<OfferDetailPage />} />
                  <Route path="/sales/contracts/:id" element={<ContractDetailPage />} />
                </Route>
                <Route element={<RequireModuleRead screen="/valuations" />}>
                  <Route path="/valuations" element={<ValuationsListPage />} />
                  <Route path="/valuations/new" element={<ValuationCreatePage />} />
                  <Route path="/valuations/:id" element={<ValuationDetailPage />} />
                </Route>
              </Route>
              {/* KAN-809, KAN-810: the planner and the workshop orders are Aftersales' — a Betrieb
                  without the module never reaches them. */}
              <Route element={<RequireEntitlement module="aftersales" />}>
                <Route element={<RequireModuleRead screen="/planner" />}>
                  <Route path="/planner" element={<PlannerDayPage />} />
                </Route>
                <Route element={<RequireModuleRead screen="/aftersales" />}>
                  <Route path="/aftersales" element={<ServiceOrdersListPage />} />
                  <Route path="/aftersales/orders/:id" element={<ServiceOrderDetailPage />} />
                  {/* KAN-1266: «Abschluss», the order's process up to «Rechnungsbereit». */}
                  <Route path="/aftersales/orders/:id/closing" element={<ServiceOrderClosingPage />} />
                </Route>
                <Route element={<RequireModuleRead screen="/parts" />}>
                  {/* KAN-963: «Teile» — Aftersales' area (ADR-258; the switch «Parts» only adds shelf
                      work): one layout with a tab per screen that has shipped (decision 185), and
                      the article's page (T3) and the supplier's (T15) outside it. */}
                  <Route path="/parts" element={<PartsLayout />}>
                    <Route index element={<PartsIndexRedirect />} />
                    <Route path="articles" element={<ArticlesListPage />} />
                    <Route path="suppliers" element={<SuppliersListPage />} />
                    <Route path="without-order" element={<WithoutOrderListPage />} />
                  </Route>
                  <Route path="/parts/articles/:id" element={<ArticleDetailPage />} />
                  <Route path="/parts/suppliers/:contactId" element={<SupplierDetailPage />} />
                </Route>
              </Route>
            </Route>
            {/* KAN-814 part 4b: the technician's phone, P1 and P2 — Aftersales' (404 without it). His own
                work, not a reading of the workshop: no reading right closes it (KAN-872). */}
            <Route element={<PhoneLayout />}>
              {/* KAN-1873: «Meine Zeit» on the phone, everybody's: behind no module. */}
              <Route path="/my-time" element={<PhoneTimePage />} />
              <Route element={<RequireEntitlement module="aftersales" />}>
                <Route path="/workshop" element={<WorkshopMyDayPage />} />
                <Route path="/workshop/jobs/:jobId" element={<WorkshopJobPage />} />
                {/* KAN-1179: the phone menu's notifications, in the phone shell. */}
                <Route path="/workshop/notifications" element={<WorkshopNotificationsPage />} />
              </Route>
            </Route>
            {/* KAN-1777: a trial, reachable by its address only; it opens without reception, so it asks for
                the session itself. Removed with the trial. */}
            <Route path="/handover-trial" element={<HandoverTrialPage />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </RouteSuspense>
        </CommissioningProvider>
      </AuthProvider>
    </BrowserRouter>
  )
}
