import { Navigate, useLocation, useParams } from 'react-router-dom'
import { settingAreaPath } from '../shared/settingScreens'

/**
 * The address the setup checklist links a setting to, the settings area's (KAN-805 PR-3; KAN-910
 * criterion 29): the API names the area, the SPA the screen, and `shared/settingScreens.ts` says
 * which. Permanent, with query string and anchor, as
 * `MovedAddress`: stored notifications and bookmarks name it too.
 */
export function SettingsAreaAddress() {
  const { area = '' } = useParams()
  const { search, hash } = useLocation()
  return <Navigate to={`${settingAreaPath(area)}${search}${hash}`} replace />
}
