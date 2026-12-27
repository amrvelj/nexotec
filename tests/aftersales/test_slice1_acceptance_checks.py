"""KAN-817, criterion 8: the 49 checks of Aftersales build slice 1 (section 7) as automated tests.

Each check of the slice page is a sentence that is true or false on the finished product. This
index names, per check, the tests that prove it; the suite runs them (`scripts/dev/check`
runs every test of `tests/`). The index fails when a check has no test, or when a named test no
longer exists — a renamed or deleted test cannot drop a check silently. The hand-over lists
the run; the run by hand on staging, in German, follows the merge (staging deploys from
`main`).
"""

from __future__ import annotations

import ast
import re
from functools import cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

A = "tests/aftersales/"
P = "tests/planning/"
PL = "tests/platform/"
F = "frontend/apps/dms/src/modules/aftersales/"

# Checks the slice cannot yet prove in full, with the ticket that closes them. (Check 35's eighth
# reason, «VIN fehlt», came with KAN-862: no longer open, KAN-1005 PR-6.)
OPEN: dict[int, str] = {
}

CHECKS: dict[int, list[str]] = {
    # Order and answer
    1: [A + "test_kan810_service_order.py::test_check_1_a_new_order_has_its_number_from_the_range_and_is_a_draft"],
    2: [A + "test_kan810_service_order.py::test_check_2_a_blocked_contact_or_invoice_recipient_is_refused_with_the_reason"],
    3: [A + "test_kan811_answers.py::test_check_3_a_job_accepted_without_a_price_keeps_its_yes_however_many_positions_follow"],
    4: [A + "test_kan811_answers.py::test_check_4_the_first_accepted_job_accepts_the_order_and_the_answer_says_who_how_when"],
    # Check 5 (the reset) is replaced by slice 2's checks 136, 142 and 143 (ruling 188; KAN-1005 PR-6):
    # their proofs stand here for it; a text alone still changes nothing (decision 31).
    5: [A + "test_kan1005_additions.py::test_check_136_a_line_costing_more_than_accepted_is_asked_as_a_whole_and_only_its_addition_waits",
        A + "test_kan1005_additions.py::test_check_142_paying_less_never_resets_and_back_up_to_the_agreed_total_is_no_addition",
        A + "test_kan1005_additions.py::test_check_143_a_higher_price_is_asked_as_a_whole_and_the_line_is_billed_as_accepted_until_the_yes",
        A + "test_kan811_answers.py::test_correcting_the_text_changes_nothing"],
    6: [A + "test_kan811_answers.py::test_check_6_changing_an_accepted_job_while_a_clock_runs_asks_first_and_names_the_person",
        A + "test_kan1005_additions.py::test_check_6_with_a_real_clock_the_change_asks_first_and_the_work_goes_on_while_the_addition_waits"],
    7: [A + "test_kan811_answers.py::test_check_7_a_job_with_clocked_time_cannot_be_deleted_but_can_be_declined"],
    8: [A + "test_kan811_answers.py::test_check_8_declining_an_accepted_job_with_clocked_time_asks_hours_billed_and_stops_its_clocks",
        A + "test_kan811_answers.py::test_check_8_a_stopped_job_is_not_changed_or_answered_again"],
    9: [A + "test_kan810_service_order.py::test_check_9_an_order_with_a_clock_that_has_run_cannot_be_cancelled"],
    10: [A + "test_kan810_service_order.py::test_check_10_a_cancelled_order_shows_who_when_and_why",
         A + "test_kan812_order_in_planner.py::test_check_10_a_cancelled_order_releases_all_its_bookings_and_shows_who_when_why"],
    # Money
    11: [A + "test_kan810_positions.py::test_check_11_labour_by_time_takes_the_category_rate_and_names_its_source",
         A + "test_kan810_positions.py::test_check_11_a_rate_agreed_with_the_invoice_recipient_comes_first"],
    12: [A + "test_kan810_positions.py::test_check_12_typed_net_the_gross_follows_and_typed_gross_the_net_follows",
         A + "test_kan810_positions.py::test_check_12_a_rate_typed_with_vat_is_read_with_vat"],
    13: ["tests/core/test_kan807_money.py::test_check_13_net_vat_rounding_and_total"],
    14: [A + "test_kan816_ready_for_billing.py::test_check_14_the_order_and_the_package_show_the_same_total_once_a_time_is_chosen"],
    15: [PL + "test_kan806_labour_rates.py::test_check_15_a_new_rate_starts_on_a_date_and_earlier_days_keep_theirs",
         PL + "test_kan806_labour_rates_api.py::test_check_15_through_the_api_a_rate_in_use_stays_one_to_come_is_withdrawn"],
    # Planning
    16: [A + "test_kan812_order_in_planner.py::test_check_16_the_car_of_the_order_cannot_stand_at_two_workplaces_and_the_refusal_leaves_the_order",
         P + "test_kan808_booking_rules.py::test_another_car_on_a_taken_workplace_is_refused"],
    17: [P + "test_kan808_booking_rules.py::test_two_people_on_one_job_are_booked_and_one_person_twice_on_it_is_refused"],
    18: [P + "test_kan808_booking_rules.py::test_outside_working_hours_warns_and_writes_nothing",
         P + "test_kan808_booking_rules.py::test_a_booking_made_against_the_warning_keeps_the_code_the_name_and_the_time"],
    19: [A + "test_kan812_order_in_planner.py::test_check_19_moving_the_pick_up_moves_its_slot_and_marks_the_work_left_behind_it"],
    20: [A + "test_kan812_order_in_planner.py::test_check_20_declining_a_job_releases_its_work_not_started_and_keeps_what_started"],
    21: [A + "test_kan812_order_in_planner.py::test_check_21_no_show_is_not_offered_before_the_drop_off_time",
         A + "test_kan812_order_in_planner.py::test_check_21_no_show_after_the_drop_off_releases_the_bookings_and_ends_with_a_new_date"],
    # The car
    22: [A + "test_kan813_stay.py::test_check_22_a_mileage_is_required_and_a_whole_number_from_0",
         A + "test_kan813_stay.py::test_check_22_a_lower_mileage_than_the_last_is_taken_and_flagged"],
    23: [A + "test_kan813_stay.py::test_check_23_a_car_that_is_here_cannot_be_received_a_second_time",
         A + "test_kan813_stay.py::test_check_23_a_second_order_for_a_car_that_is_here_joins_the_stay_and_shows_it"],
    24: [A + "test_kan813_stay.py::test_check_24_the_mileage_of_the_reception_is_on_the_cars_record"],
    # The technician
    25: [A + "test_kan814_technician_day.py::test_my_day_lists_the_jobs_planned_for_him_today_with_time_workplace_and_plate",
         A + "test_kan814_clock.py::test_check_25_the_technicians_own_routes_carry_no_money"],
    26: [A + "test_kan814_clock.py::test_check_26_no_clock_before_the_car_is_received",
         A + "test_kan814_clock.py::test_check_26_no_clock_on_a_job_the_customer_has_not_accepted",
         A + "test_kan814_clock.py::test_check_26_no_clock_on_a_frozen_order"],
    27: [A + "test_kan814_clock.py::test_check_27_a_second_start_stops_the_first_at_the_same_instant_and_names_it"],
    28: [A + "test_kan814_clock.py::test_check_28_done_ends_his_own_clock_and_records_who_and_when",
         A + "test_kan814_clock.py::test_check_28_with_a_colleague_clocked_done_asks_first_and_names_him"],
    29: [A + "test_kan814_clock.py::test_check_29_open_again_until_ready_for_billing"],
    30: [A + "test_kan814_clock_corrections.py::test_check_30_a_longer_time_needs_a_reason",
         A + "test_kan814_clock_corrections.py::test_check_30_yesterdays_clock_he_cannot_change"],
    31: [A + "test_kan814_clock_corrections.py::test_check_31_the_desk_corrects_any_clock_with_a_reason_and_the_old_value_stays",
         A + "test_kan814_clock_corrections.py::test_check_31_two_clocks_of_one_person_never_overlap"],
    # Check, billing, handover
    32: [A + "test_kan815_quality_check.py::test_check_32_without_check_needed_all_work_done_is_checked_and_no_check_is_offered"],
    # Check 33 as ruling 227 words it (KAN-1103): who clocked checks only with a reason, as a «Selbstkontrolle».
    33: [A + "test_kan815_quality_check.py::test_check_33_somebody_who_clocked_on_the_order_cannot_check_it",
         A + "test_kan1103_self_check.py::test_check_33_somebody_who_clocked_is_refused_without_a_reason",
         A + "test_kan1103_self_check.py::test_check_33_a_self_check_passed_with_a_reason_is_kept_and_shown",
         A + "test_kan1103_self_check.py::test_check_33_a_self_check_not_passed_needs_its_note_as_well",
         F + "components/order-closing/QualityCheckCard.render.test.tsx::the card asks the person who clocked for the reason"],
    34: [A + "test_kan815_quality_check.py::test_check_34_a_failed_check_needs_a_note",
         A + "test_kan815_quality_check.py::test_check_34_a_fail_is_back_in_work_marked_and_still_listed_after_a_later_pass"],
    # One test per reason of section 3.7. The eighth, «VIN fehlt» (ruling 185), is KAN-862's.
    35: [A + "test_kan816_ready_for_billing.py::test_refused_while_no_job_is_accepted",
         A + "test_kan816_ready_for_billing.py::test_refused_while_a_job_waits_for_the_answer",
         A + "test_kan816_ready_for_billing.py::test_refused_while_the_hours_of_a_stopped_job_are_not_decided",
         A + "test_kan816_ready_for_billing.py::test_refused_while_a_clock_runs",
         A + "test_kan816_ready_for_billing.py::test_refused_while_the_car_is_not_received",
         A + "test_kan816_ready_for_billing.py::test_refused_while_work_is_not_done",
         A + "test_kan816_ready_for_billing.py::test_refused_while_the_check_is_open",
         A + "test_kan816_ready_for_billing.py::test_refused_while_a_position_by_time_has_no_chosen_time",
         A + "test_kan862_order_without_vin.py::test_rechnungsbereit_is_stopped_while_the_vin_is_missing"],
    36: [A + "test_kan816_ready_for_billing.py::test_counted_time_above_the_offered_time_warns_and_does_not_stop"],
    37: [A + "test_kan816_ready_for_billing.py::test_ready_for_billing_makes_the_package_freezes_the_order_and_states_the_fact"],
    38: [A + "test_kan816_ready_for_billing.py::test_with_a_kreditsperre_the_terms_are_at_pick_up_and_locked",
         A + "test_kan817_departure.py::test_check_38_with_a_kreditsperre_the_handover_needs_payment_received"],
    39: [A + "test_kan817_departure.py::test_check_39_handover_refused_while_the_order_is_not_ready_for_billing"],
    40: [A + "test_kan817_departure.py::test_check_40_two_orders_on_one_car_leave_in_one_step"],
    41: [A + "test_kan817_departure.py::test_check_41_a_cancelled_order_with_the_car_here_stays_listed_until_festhalten",
         A + "test_kan817_departure.py::test_check_41_festhalten_refused_while_another_order_holds_the_stay"],
    42: [A + "test_kan810_service_order.py::test_check_42_a_role_without_service_orders_cannot_open_the_list",
         A + "test_kan810_service_order.py::test_check_42_a_betrieb_without_the_module_gets_not_found",
         A + "test_kan816_ready_for_billing.py::test_a_technician_cannot_confirm_ready_for_billing",
         A + "test_kan817_departure.py::test_check_42_a_technician_cannot_cancel",
         A + "test_kan814_clock_corrections.py::test_check_42_a_technician_cannot_correct_another_persons_clock",
         A + "test_kan817_departure.py::test_check_42_a_technician_cannot_hand_over_or_record_a_departure"],
    43: [A + "test_kan816_ready_for_billing.py::test_with_a_step_of_15_minutes_37_counted_minutes_are_proposed_as_45",
         A + "test_kan816_ready_for_billing.py::test_without_a_step_37_counted_minutes_are_proposed_as_37"],
    # Catalogue and work units
    44: [A + "test_kan818_service_catalogue.py::test_check_44_a_package_brings_its_positions_times_and_check_needed_priced_at_the_rate_of_the_day"],
    45: [A + "test_kan818_service_catalogue.py::test_check_45_changing_or_deactivating_a_package_changes_no_order_and_an_inactive_one_is_not_offered"],
    46: [A + "test_kan818_service_catalogue.py::test_check_46_a_name_per_language_and_as_typed_where_there_is_none"],
    47: [A + "test_kan810_positions.py::test_check_47_nine_work_units_at_twelve_per_hour_and_chf_100_are_chf_75",
         A + "test_kan810_positions.py::test_check_47_the_same_position_in_a_betrieb_on_hours_shows_hours"],
    48: [A + "test_kan810_positions.py::test_check_48_changing_the_unit_or_the_work_units_per_hour_changes_no_position"],
    49: [PL + "test_kan806_labour_rates.py::test_check_49_work_units_need_work_units_per_hour",
         # «The clock shows hours and minutes in both cases» (vitest): a Betrieb on hours (the phone's
         # P2, «1 h 53 min» beside «1.5 h») and one on work units (the desk's «Arbeit & Zeit», AW).
         F + "pages/WorkshopPhone.render.test.tsx::heads with the plate and the job, shows the times per position",
         F + "components/order-detail/WorkTimeTab.render.test.tsx::shows each labour position with its offered time in AW"],
    # Version 0.9 (5.12.2026) added checks 50 to 54, each built by its ticket of slice 2; listed as they land.
    50: [A + "test_kan1005_desk_finishes_for_a_technician.py::test_check_50_the_desk_marks_a_position_done_for_him_and_the_position_says_who_when_why",
         A + "test_kan1005_desk_finishes_for_a_technician.py::test_check_50_he_is_told_and_nobody_else_is",
         A + "test_kan1005_desk_finishes_for_a_technician.py::test_check_50_refused_while_the_vin_is_missing",
         A + "test_kan1005_desk_finishes_for_a_technician.py::test_check_50_a_technician_cannot_do_it_and_a_frozen_order_refuses",
         F + "components/order-detail/DeskFinishDialogs.render.test.tsx::check 50: a position done for him shows his name"],
    51: [A + "test_kan1005_desk_finishes_for_a_technician.py::test_check_51_the_desk_adds_worked_time_for_him_and_it_shows_who_recorded_it",
         A + "test_kan1005_desk_finishes_for_a_technician.py::test_check_51_he_is_told",
         A + "test_kan1005_desk_finishes_for_a_technician.py::test_check_51_it_never_overlaps_another_clock_of_his",
         A + "test_kan1005_desk_finishes_for_a_technician.py::test_check_51_the_choice_of_the_time_to_bill_opens_again",
         F + "components/order-detail/DeskFinishDialogs.render.test.tsx::check 51: an added clock shows who added it"],
    53: [A + "test_kan964_take_back.py::test_check_53_taken_back_the_order_is_accepted_again_and_version_1_stays_marked",
         A + "test_kan964_take_back.py::test_check_53_the_next_rechnungsbereit_makes_version_2_and_both_stay_visible",
         A + "test_kan964_take_back.py::test_check_53_always_with_a_reason_and_only_from_ready_for_billing",
         A + "test_kan964_take_back.py::test_check_53_a_technician_cannot_take_it_back",
         A + "test_kan964_take_back.py::test_check_53_once_finance_invoiced_the_version_it_is_refused_naming_the_credit_note",
         F + "pages/ServiceOrderClosingPage.render.test.tsx::KAN-964: «Rechnungsbereit zurücknehmen» asks for the reason"],
    52: [A + "test_kan1005_handover_payment.py::test_check_52_the_handover_records_amount_method_who_and_when",
         A + "test_kan1005_handover_payment.py::test_a_wrong_entry_is_corrected_by_a_new_entry_with_a_reason",
         A + "test_kan1005_handover_payment.py::test_the_database_refuses_a_change_of_a_payment",
         A + "test_kan1005_handover_payment.py::test_a_stay_ticked_before_reads_as_amount_not_known"],
    54: [A + "test_kan964_complete_package.py::test_check_54_the_package_keeps_the_date_the_address_the_payer_and_the_car",
         A + "test_kan964_complete_package.py::test_check_54_changing_the_contact_or_the_car_afterwards_changes_no_version",
         A + "test_kan964_complete_package.py::test_d1_the_latest_done_or_clock_end_else_the_rechnungsbereit_day",
         A + "test_kan964_complete_package.py::test_d2_without_any_address_it_warns_and_the_package_says_no_address",
         A + "test_kan964_complete_package.py::test_d4_the_package_keeps_the_plate_and_its_read_goes_into_no_audit_log",
         A + "test_kan964_complete_package.py::test_d4_after_the_car_left_a_new_version_still_keeps_the_plate",
         A + "test_kan964_take_back.py::test_check_54_a_version_and_its_withdrawal_cannot_be_changed_in_the_database",
         F + "pages/ServiceOrderClosingPage.render.test.tsx::KAN-964 criterion 7: a version shows the date"],
}

# KAN-1010 criterion 7: the checks a recorded test drive (frontend/apps/dms/e2e-drives/, ADR-367) also
# proves on the screen - in a real browser, in German, locally and on staging - named by the drive's
# file and its title. A drive proves what a person sees, often only a part of a check: the comment
# says which part. Every check keeps its tests above (no test is deleted because a drive covers the
# same ground), so a check listed here is proven by both, any other by its tests only.
DRIVE = "frontend/apps/dms/e2e-drives/drives/"
ORDER_AND_ARRIVAL = DRIVE + "slice1-order-and-arrival.drive.ts::Ein Auftrag entsteht, und das Fahrzeug ist da"
WORKSHOP_DAY = DRIVE + "slice1-workshop-day.drive.ts::Ein Werkstatttag: vom Auftrag bis «Rechnungsbereit»"
CUSTOMER_ANSWERS = DRIVE + "slice1-customer-answers.drive.ts::Der Kunde antwortet: ja, nein und eine Ergänzung"
REFUSALS = DRIVE + "slice1-refusals.drive.ts::Was abgelehnt wird: der Schalter versucht, was nicht geht"
HANDOVER_PAYMENT = DRIVE + "slice1-handover-payment.drive.ts::Übergabe mit Zahlung: eine Kundin mit Kreditsperre holt ihr Fahrzeug ab"
TWO_PEOPLE = DRIVE + "slice1-two-people.drive.ts::Zwei Personen: der Techniker und der Serviceberater am selben Auftrag, die Verkäuferin ohne Werkstatt"
# Slice 2's drive of AS2-02 (KAN-964), which built check 53; the slice-2 index names its other checks.
ARTICLE_TAKE_BACK = DRIVE + "slice2-article-take-back.drive.ts::Ein Artikel am Auftrag, und «Rechnungsbereit» zurückgenommen"

DRIVES: dict[int, list[str]] = {
    # A new order shows its number «SA-…» and «Entwurf».
    1: [ORDER_AND_ARRIVAL, WORKSHOP_DAY],
    # A «Gesperrt» contact gets no order: the dialog names the block's reason and stays (not: a blocked
    # invoice recipient).
    2: [REFUSALS],
    # The yes at the desk makes the order «Angenommen» instead of «Entwurf» and says how, who and when;
    # one yes is enough while another group is declined (with its note).
    4: [WORKSHOP_DAY, CUSTOMER_ANSWERS],
    # As slice 2's check 136 replaced it: a line added to an accepted group opens «Ergänzung 1», which
    # waits for its own answer with what it costs more, and the group keeps its yes (not: a higher
    # price, paying less, or a text that changes nothing).
    5: [CUSTOMER_ANSWERS],
    # The package made at «Rechnungsbereit» shows the order's total.
    14: [WORKSHOP_DAY],
    # «-5» km is refused with the screen's sentence; a whole number is taken (not: a lower one flagged).
    22: [ORDER_AND_ARRIVAL],
    # A car that is here offers no second «Fahrzeug ist da» (not: a second order joining the stay).
    23: [REFUSALS],
    # No «CHF» on the technician's phone, from the search to «Fertig» (not: his jobs of today, which
    # needs a booking).
    25: [WORKSHOP_DAY],
    # «Fertig» ends his running clock; with a colleague still stamped in, the phone first asks, naming the
    # colleague, and confirmed it ends both clocks (not: that the colleague is told).
    28: [WORKSHOP_DAY, TWO_PEOPLE],
    # Somebody who stamped in on the order is not its checker without a reason: the dialog says so, saving
    # without one is refused with the screen's sentence, and with one the check reads «Selbstkontrolle»
    # with its reason (ruling 227; not: that a person who never stamped in checks it plainly).
    33: [TWO_PEOPLE],
    # «Nicht bestanden» needs a note; with it the order is back in work, marked «Kontrolle nicht bestanden»
    # (not: still listed after a later pass).
    34: [REFUSALS],
    # «Rechnungsbereit» lists what stops it in words, and a reason goes once resolved: no group accepted and
    # the car not received, then the work not done, then the open check after a failed one (not: the other
    # reasons of section 3.7).
    35: [REFUSALS],
    # With a Kreditsperre the terms read «Bei Abholung», locked; the handover asks for the payment, refuses
    # an amount below the total naming what is missing (KAN-1005 D2 = A), and the car leaves once the
    # whole total is recorded.
    38: [HANDOVER_PAYMENT],
    # No handover is offered before «Rechnungsbereit» (not: a second order of the stay holding it back).
    39: [REFUSALS],
    # A role without workshop orders - the seller - has no «Aufträge» in her sidebar; the list's address and
    # the order's own say «Kein Zugriff» and show nothing of an order (KAN-872; not: the
    # API's refusal of her writes, which stays in its test; not: a Betrieb without the module, which the test
    # Betrieb cannot show - it is one Betrieb with every module; not: the technician's refusals at the desk).
    42: [TWO_PEOPLE],
    # A package from the catalogue brings its labour with its time, priced at the category's rate (the
    # seed's «Mechanik»; not: that the rate of that day wins over an older one).
    44: [WORKSHOP_DAY],
    # The desk marks the work done for the technician with a reason, and the position says for whom, who
    # recorded it and when (not: that he is told, and the refusal while the VIN is missing).
    50: [HANDOVER_PAYMENT],
    # The handover records the amount, how it was paid, who took it and when (not: a correction of a wrong
    # entry, and that the record cannot be changed, also not in the database).
    52: [HANDOVER_PAYMENT],
    # «Rechnungsbereit zurücknehmen» needs a reason; with it the order is «Angenommen» again and version 1
    # stays, marked «Zurückgenommen» with who, when and why; the next «Rechnungsbereit» makes version 2
    # and both stay visible (not: after the car left, the technician refused, or once invoiced).
    53: [ARTICLE_TAKE_BACK],
    # The package keeps the date of the work, the recipient with the address, the car with VIN and
    # mileage (not: that a later change leaves it as it was).
    54: [WORKSHOP_DAY],
}


# KAN-1010 criterion 5: every screen of slice 1 looked at once, on staging, in German - as the advisor
# on a desktop window and as the technician on a phone-sized one. The slice page lists its screens in
# section 4 (version 0.9); the tour drive opens each of them and leaves one screenshot per screen in
# the record, and what the look at those screenshots found is on the ticket (each defect a ticket of
# its own). Here each screen names the step titles of the tour that show it (a step title starts with
# the screen's name), so a screen the tour no longer opens fails below. A tour, not a proof: what a
# screen must do stays with the checks above.
TOUR = DRIVE + "slice1-every-screen.drive.ts"
TOUR_TITLE = "Jeder Bildschirm von Slice 1, einmal angesehen: am Schreibtisch und am Telefon"
SCREENS: dict[str, list[str]] = {
    # At the desk.
    "D1 order list with its chips": ["D1 Die Auftragsliste mit ihren Schnellfiltern"],
    "D2 new order": ["D2 Neuer Auftrag: Kontakt gewählt, das Fahrzeug mit seiner VIN erfasst"],
    "D3 positions": ["D3 Positionen: der neue Auftrag im Entwurf"],
    "D3 overview": ["D3 Übersicht"],
    "PL3 the planning tab of D3": ["PL3 Die Planung am Auftrag", "PL3 Die Annahme festlegen: gestern früh, mit einem Slot im Planer"],
    "D3 reception": ["D3 Annahme"],
    "D3 work and time": ["D3 Arbeit & Zeit"],
    "D3 billing": ["D3 Verrechnung: die Seite «Abschluss»"],
    "D3 history": ["D3 Verlauf"],
    "D8 record answer": ["D8 Antwort erfassen"],
    "D10 quality check": ["D10 Qualitätskontrolle"],
    "D11 «Rechnungsbereit»": ["D11 «Rechnungsbereit» bestätigen"],
    "D12 handover, a cancelled order whose car is in the house, «Fahrzeug geht: festhalten»": [
        "D12 Fahrzeug übergeben",
        "D12 Ein stornierter Auftrag, dessen Fahrzeug noch bei uns steht",
        "D12 «Fahrzeug geht: festhalten»",
    ],
    "D13 position": ["D13 Position: ein Paket aus dem Servicekatalog"],
    "D14 «Fahrzeug ist da»": ["D14 Fahrzeug ist da"],
    "D16 no-show and cancel": [
        "D16 Nicht erschienen und stornieren: das Menü eines zweiten Auftrags",
        "D16 Nicht erschienen?",
        "D16 Auftrag stornieren",
    ],
    "D21 correct a clock": ["D21 Eine Stempelung korrigieren"],
    # Planning.
    "PL1 planner": ["PL1 Der Planer: ein Tag, eine Zeile je Person und Arbeitsplatz"],
    "PL2 booking": ["PL2 Einplanen: die Gruppe im Planer buchen"],
    "PL4 block a resource": ["PL4 Eine Ressource blockieren"],
    # On the phone.
    "P1 start": ["P1 Der Techniker am Telefon: sein Start mit den Fahrzeugen im Haus"],
    "P2 job": ["P2 Die Gruppe am Telefon, noch nicht begonnen", "P2 Die Uhr läuft", "P2 Fertig gemeldet"],
    # Dealer Administration.
    "Labour rates": ["Verwaltung: Stundenansätze"],
    "Service catalogue (S1)": ["Verwaltung: Servicekatalog"],
    "Planner resources (S7)": ["Verwaltung: Planer-Ressourcen"],
    # KAN-910: the settings of the planner and of the order are values of «Erweitert».
    "Settings of the planner and of the order": [
        "Verwaltung: Erweitert, die Übersicht",
        "Verwaltung: Grundwerte des Planers und des Auftrags",
    ],
    # Changed.
    "X7 sidebar «Aufträge» and «Planer»": ["X7 Der Serviceberater meldet sich an: «Aufträge» und «Planer» in der Seitenleiste"],
}


@cache
def _tests_in(path: str) -> frozenset[str]:
    if path.endswith(".tsx"):
        # A vitest file: the names are the `it('…')` titles; a node id names a title's start.
        return frozenset(re.findall(r"\bit\(\s*'((?:[^'\\]|\\.)*)'", (ROOT / path).read_text(encoding="utf-8")))
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return frozenset(
        node.name for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test_")
    )


def test_every_check_of_section_7_has_its_tests():
    # Checks 1 to 49 all have tests, and version 0.9's checks 50 to 54 (KAN-1005: 50, 51, 52; KAN-964: 53, 54).
    assert set(range(1, 55)) == set(CHECKS)
    assert all(CHECKS[n] for n in CHECKS)


def test_the_checks_still_open_are_named_with_their_ticket():
    """Never rounded up: a check the slice cannot prove in full yet is listed with what closes it."""

    assert OPEN == {
    }


def test_every_named_test_exists():
    missing = []
    for number, node_ids in CHECKS.items():
        for node_id in node_ids:
            path, name = node_id.split("::")
            names = _tests_in(path) if (ROOT / path).is_file() else frozenset()
            if not any(test == name or (path.endswith(".tsx") and test.startswith(name)) for test in names):
                missing.append(f"check {number}: {node_id}")
    assert not missing, "A test the slice's checks name is gone:\n" + "\n".join(missing)


@cache
def _drives_in(path: str) -> frozenset[str]:
    """The titles of a drive file's tests: `test('…', …)`."""

    return frozenset(re.findall(r"\btest\(\s*'((?:[^'\\]|\\.)*)'", (ROOT / path).read_text(encoding="utf-8")))


def test_every_named_drive_exists():
    """A renamed or deleted drive cannot leave a check claiming it."""

    missing = []
    for number, drive_ids in DRIVES.items():
        for drive_id in drive_ids:
            path, title = drive_id.split("::")
            titles = _drives_in(path) if (ROOT / path).is_file() else frozenset()
            if title not in titles:
                missing.append(f"check {number}: {drive_id}")
    assert not missing, "A drive the slice's checks name is gone:\n" + "\n".join(missing)


@cache
def _steps_in(path: str) -> frozenset[str]:
    """The titles of a drive file's steps: `step(<page>, testInfo, '…', …)`."""

    source = (ROOT / path).read_text(encoding="utf-8")
    titles = re.findall(r"\bstep\(\s*\w+,\s*testInfo,\s*'((?:[^'\\]|\\.)*)'", source)
    # A title written any other way (a template or a double-quoted string) would escape the tests below.
    assert len(titles) == len(re.findall(r"\bstep\(\s*\w+,\s*testInfo,", source)), f"{path}: a step's title is not a plain '…' string"
    return frozenset(titles)


# Section 4 of the slice page (version 0.9), as the screens it lists: at the desk, the planner, the
# phone, the sidebar - each by its name there - and the four administration screens, which the page
# names but does not number (by the first word of their key in SCREENS). A screen added there is added
# here and to the tour.
SECTION_4 = {
    "D1", "D2", "D3", "D8", "D10", "D11", "D12", "D13", "D14", "D16", "D21",
    "PL1", "PL2", "PL3", "PL4", "P1", "P2", "X7",
    "Labour", "Service", "Planner", "Settings",
}
NUMBERED = {screen for screen in SECTION_4 if any(character.isdigit() for character in screen)}


def test_the_tour_is_a_drive():
    assert TOUR_TITLE in _drives_in(TOUR)


def test_every_screen_of_section_4_is_on_the_tour():
    """KAN-1010 criterion 5: a screen the tour no longer opens cannot drop out of the record silently."""

    named = {name.split(" ")[0] for name in SCREENS}
    assert SECTION_4 <= named, f"A screen of section 4 has no step of the tour: {sorted(SECTION_4 - named)}"
    steps = _steps_in(TOUR)
    missing = [f"{screen}: «{title}»" for screen, titles in SCREENS.items() for title in titles if title not in steps]
    assert not missing, "A screen names a step the tour no longer has:\n" + "\n".join(missing)
    assert all(SCREENS[screen] for screen in SCREENS)


def test_a_step_of_the_tour_begins_with_the_screen_it_shows():
    """The record's sentence names its screen: a step of the tour starts with the screen's name on the
    slice page, or «Verwaltung:» for the administration screens that page names but does not number."""

    prefixes = tuple(f"{screen} " for screen in NUMBERED) + ("Verwaltung: ",)
    unnamed = sorted(title for title in _steps_in(TOUR) if not title.startswith(prefixes))
    assert not unnamed, f"A step of the tour does not name its screen: {unnamed}"


def test_a_drive_adds_to_the_tests_of_a_check_and_never_stands_for_them():
    assert set(DRIVES) <= set(CHECKS)
    assert all(CHECKS[number] for number in DRIVES)
