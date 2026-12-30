/**
 * The refusal reasons of working time and absences (KAN-1872, KAN-1873, KAN-1876, KAN-1882), spread into `apiRefusal.ts`'s
 * REASON_KEYS and split from it for the source-file size. Each one's sentence is
 * `apiRefusal.reasons.<reason>`. Both twin scans read this source: one entry per line.
 */
export const WORKTIME_REFUSAL_REASONS: readonly string[] = [
  'worktime_absence_category_fixed',
  'worktime_absence_in_the_past',
  'worktime_absence_inside_holidays',
  'worktime_absence_not_open',
  'worktime_absence_not_your_team',
  'worktime_absence_only_the_person',
  'worktime_absence_overlaps',
  'worktime_absence_own_decision',
  'worktime_absence_period_invalid',
  'worktime_break_invalid',
  'worktime_category_in_use',
  'worktime_category_inactive',
  'worktime_category_name_taken',
  'worktime_category_takes_no_holidays',
  'worktime_change_already_asked',
  'worktime_closure_not_found',
  'worktime_closure_not_their_location',
  'worktime_full_week_empty',
  'worktime_name_taken',
  'worktime_not_present',
  'worktime_pattern_date_taken',
  'worktime_pattern_frozen',
  'worktime_pattern_invalid',
  'worktime_pattern_starts_before_today',
  'worktime_person_does_not_stamp',
  'worktime_person_not_in_dealership',
  'worktime_refusal_reason_required',
  'worktime_template_unknown',
]
