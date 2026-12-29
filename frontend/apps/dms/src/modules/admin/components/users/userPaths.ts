/** The addresses of Verwaltung › Betrieb › Benutzer and of one user's page. */
export const USERS_PATH = '/administration/business/users'
export const userPath = (userId: string) => `${USERS_PATH}/${userId}`
/** The page's tab «Arbeitszeit», the one place a person's working hours are entered (KAN-1872). */
export const userWorkingTimePath = (userId: string) => `${userPath(userId)}?tab=worktime`
