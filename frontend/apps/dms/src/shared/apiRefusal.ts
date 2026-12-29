import type { TFunction } from 'i18next'
import { ApiError, NoAnswerError } from '../api/client'
import { REASON_PARAMS } from './apiRefusalParams'

type Details = Record<string, unknown>

// KAN-1006 PR-2: the sentences' values moved to `apiRefusalParams.ts` (the file-size ratchet).
export { isoDayText } from './apiRefusalParams'

/**
 * KAN-437 — every `details.reason` the API states, and the key that says it
 * in the UI language. A reason whose wording a screen already had (merge,
 * vehicle roles, contract confirmation, business master data) keeps that
 * key; the rest live under `apiRefusal.reasons`. `apiRefusal.test.ts`, and
 * its backend-lane twin `tests/test_frontend_knows_backend_refusals.py`
 * (KAN-679), fail when the API raises a literal reason this table does not
 * know. The twin reads this table's source: keep one entry per line.
 */
const REASON_KEYS: Record<string, string> = {
  outbox_drain_not_in_production: 'apiRefusal.reasons.outbox_drain_not_in_production',
  bad_status: 'apiRefusal.reasons.bad_status',
  chassis_number_requires_pre_1981_registration: 'common.chassisNumberNeedsPre1981',
  confirmation_required: 'apiRefusal.reasons.confirmation_required',
  contract_not_pending: 'apiRefusal.reasons.contract_not_pending',
  contract_not_signed: 'apiRefusal.reasons.contract_not_signed',
  contract_text_missing: 'apiRefusal.reasons.contract_text_missing',
  contract_text_unavailable: 'apiRefusal.reasons.contract_text_unavailable',
  contract_text_unknown: 'apiRefusal.reasons.contract_text_unknown',
  // KAN-1376 — the deposit agreed on a contract.
  deposit_above_payable: 'apiRefusal.reasons.deposit_above_payable',
  deposit_below_signed: 'apiRefusal.reasons.deposit_below_signed',
  deposit_due_date_past: 'apiRefusal.reasons.deposit_due_date_past',
  deposit_due_date_without_amount: 'apiRefusal.reasons.deposit_due_date_without_amount',
  // KAN-1378 — the registration («Einlösung») of a sold car.
  registration_day_future: 'apiRefusal.reasons.registration_day_future',
  registration_day_missing: 'apiRefusal.reasons.registration_day_missing',
  registration_field_not_of_point: 'apiRefusal.reasons.registration_field_not_of_point',
  registration_keeper_is_buyer: 'apiRefusal.reasons.registration_keeper_is_buyer',
  registration_keeper_merged: 'apiRefusal.reasons.registration_keeper_merged',
  registration_point_not_listed: 'apiRefusal.reasons.registration_point_not_listed',
  registration_vehicle_unknown: 'apiRefusal.reasons.registration_vehicle_unknown',
  contract_priced_without_inputs: 'apiRefusal.reasons.contract_priced_without_inputs',
  creditor_prefix_needs_scor: 'apiRefusal.reasons.creditor_prefix_needs_scor',
  credit_block: 'apiRefusal.reasons.credit_block',
  // KAN-779 — the same sentence as a location's refusal, in every language. It was
  // shared while the reasons bundle sat at its 25 KB cap; since KAN-786 split it
  // into shards an own sentence fits — whether to give it one is a wording call.
  contact_address_postal_code_invalid: 'apiRefusal.reasons.location_postal_code_invalid',
  contact_already_merged: 'apiRefusal.reasons.contact_already_merged',
  contact_merged: 'apiRefusal.reasons.contact_merged',
  default_conflict: 'apiRefusal.reasons.default_conflict',
  do_not_contact: 'apiRefusal.reasons.do_not_contact',
  invalid_vin: 'common.invalidVin',
  last_manager: 'apiRefusal.reasons.last_manager',
  last_manager_elsewhere: 'apiRefusal.reasons.last_manager_elsewhere',
  merge_conflict_on_survivor: 'apiRefusal.reasons.merge_conflict_on_survivor',
  merge_into_self: 'apiRefusal.reasons.merge_into_self',
  merge_target_merged: 'apiRefusal.reasons.merge_target_merged',
  merge_vehicle_party_busy: 'apiRefusal.reasons.merge_vehicle_party_busy',
  missing_address: 'apiRefusal.reasons.missing_address',
  missing_contact: 'apiRefusal.reasons.missing_contact',
  no_best_match: 'apiRefusal.reasons.no_best_match',
  offer_has_contract: 'apiRefusal.reasons.offer_has_contract',
  qr_iban_needs_qr_reference: 'apiRefusal.reasons.qr_iban_needs_qr_reference',
  qr_reference_needs_qr_iban: 'apiRefusal.reasons.qr_reference_needs_qr_iban',
  session_absolute_hours_out_of_bounds: 'apiRefusal.reasons.session_absolute_hours_out_of_bounds',
  session_idle_minutes_out_of_bounds: 'apiRefusal.reasons.session_idle_minutes_out_of_bounds',
  trade_in_valuation_expired: 'apiRefusal.reasons.trade_in_valuation_expired',
  uid_already_onboarded: 'apiRefusal.reasons.uid_already_onboarded',
  unknown_reference_code: 'apiRefusal.reasons.unknown_reference_code',
  vehicle_not_changed: 'apiRefusal.reasons.vehicle_not_changed',
  vehicle_party_exists: 'apiRefusal.reasons.vehicle_party_exists',
  vehicle_party_future_holder: 'apiRefusal.reasons.vehicle_party_future_holder',
  vin_differs_from_configuration: 'apiRefusal.reasons.vin_differs_from_configuration',
  // KAN-217 PR-3 — SMS and WhatsApp are the Betrieb's own accounts, and a send
  // needs one connected for its channel (in their screen's bundle: the reasons file is at its size limit).
  messaging_not_connected: 'apiRefusal.reasons.messaging_not_connected',
  messaging_provider_tenant_only: 'apiRefusal.reasons.messaging_provider_tenant_only',
  // KAN-221 PR-6 — the Platform users panel's revoke.
  last_platform_admin: 'apiRefusal.reasons.last_platform_admin',
  platform_admin_self_revoke: 'apiRefusal.reasons.platform_admin_self_revoke',
  staff_role_is_the_only_role: 'apiRefusal.reasons.staff_role_is_the_only_role',
  // KAN-914 (D-A-53) — staff change a trading Betrieb's identity, VAT, fiscal defaults or bank account.
  staff_reason_required: 'apiRefusal.reasons.staff_reason_required',
  // KAN-712 — the dealership PATCH's status rule (no screen sends a status).
  status_not_patchable: 'apiRefusal.reasons.status_not_patchable',
  status_required: 'apiRefusal.reasons.status_required',
  status_transition_not_allowed: 'apiRefusal.reasons.status_transition_not_allowed',
  use_activation_procedure: 'apiRefusal.reasons.use_activation_procedure',
  use_offboarding_procedure: 'apiRefusal.reasons.use_offboarding_procedure',
  // KAN-844 — the dealership PATCH's VAT rate range (app/core/money.py's, ADR-215).
  vat_rate_out_of_range: 'apiRefusal.reasons.vat_rate_out_of_range',
  // KAN-1628 — the dealership PATCH's ageing hints.
  ageing_alert_threshold_below_one: 'apiRefusal.reasons.ageing_alert_threshold_below_one',
  ageing_alert_threshold_repeated: 'apiRefusal.reasons.ageing_alert_threshold_repeated',
  // KAN-225 — the publishing profile's files and lead routing.
  ...Object.fromEntries(
    [
      'agb_not_a_pdf',
      'agb_too_large',
      'image_not_an_image',
      'image_too_large',
      'image_too_small',
      'image_unreadable',
      'lead_recipient_not_a_user',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
  // KAN-227 — the AI prompts and «Text vorschlagen».
  ...Object.fromEntries(
    [
      'ai_not_connected',
      'ai_prompt_code_unknown',
      'ai_prompt_empty',
      'ai_prompt_exists',
      'ai_prompt_missing',
      'ai_prompt_placeholder_invalid',
      'ai_prompt_placeholder_unresolved',
      'ai_prompt_seed_language_missing',
      'ai_prompt_seed_not_shipped',
      'ai_provider_not_configured',
      'ai_provider_unavailable',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
  // KAN-215 — contact mail through the dealer's own mailbox (`provider_unavailable`
  // is said by KAN-552's entry below).
  ...Object.fromEntries(
    [
      'already_disconnected',
      'business_mailbox_in_error',
      'consent_incomplete',
      'consent_not_granted',
      'delegation_not_granted',
      'id_token_invalid',
      'link_expired',
      'mail_provider_not_configured',
      'mail_provider_platform_only',
      'mailbox_already_connected',
      'mailbox_not_in_tenant',
      'no_business_mailbox_connected',
      'no_mailbox_connected',
      'no_recipient',
      'not_a_business_account',
      'not_an_administrator',
      'own_mailbox_in_error',
      'provider_declined',
      'tenant_bound_elsewhere',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
  // KAN-226 — binding a location to Google Business Profile (`link_expired`,
  // `provider_declined` and `provider_unavailable` are said by the entries
  // above and below).
  ...Object.fromEntries(
    [
      'binding_already_disconnected',
      'binding_not_pending',
      'business_profile_breaker_open',
      'business_profile_consent_incomplete',
      'business_profile_grant_refused',
      'business_profile_no_active_binding',
      'business_profile_not_configured',
      'business_profile_platform_only',
      'google_location_already_bound',
      'google_location_not_accessible',
      'location_already_bound',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
  // KAN-218 — the data export and offboarding.
  ...Object.fromEntries(
    [
      'dealership_offboarded',
      'export_already_acknowledged',
      'export_expired',
      'export_failed',
      'export_file_missing',
      'export_not_own',
      'export_requested',
      'staff_use_archive_export',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
  ...Object.fromEntries(
    [
      'already_offboarded',
      'dealership_not_offboarded',
      'export_not_acknowledged',
      'export_out_of_date',
      'offboarding_confirmation_required',
      'user_last_manager_of_sister',
      // KAN-1830: an address another user holds, in any Betrieb (unique across all of them).
      'user_email_taken',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
  // KAN-872 PR-3 (ADR-370): «darf lesen, ohne Preise» for a role that writes the module.
  read_without_prices_writer: 'apiRefusal.reasons.read_without_prices_writer',
  // KAN-872 (Anto, 24.12.2026): finance's cells are fixed at «darf lesen, mit Preisen».
  finance_reads_every_figure: 'apiRefusal.reasons.finance_reads_every_figure',
  // KAN-872 PR-3: a list sorted or filtered by a figure the reader is not shown.
  field_withheld: 'apiRefusal.reasons.field_withheld',
  // KAN-223 — Nexotec's status incidents (Platform Administration › Nexotec status).
  ...Object.fromEntries(
    [
      'status_incident_ends_before_start',
      'status_incident_language_missing',
      'status_incident_text_too_long',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
  // KAN-214 — the setup checklist, «Betrieb aktivieren» and the legal documents.
  ...Object.fromEntries(
    [
      'dealership_not_pending',
      'legal_acceptance_missing',
      'legal_document_empty',
      'legal_document_not_current',
      'legal_document_version_exists',
      'legal_document_version_invalid',
      'legal_document_version_not_newer',
      'legal_documents_not_final',
      'legal_documents_unavailable',
      'manager_only',
      'setup_checklist_incomplete',
      'setup_checklist_item_missing',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
  ...Object.fromEntries(
    [
      'accept_invitation_required',
      'access_window_closed',
      'accounting_period_closed',
      'already_revoked',
      'amount_negative',
      'brand_code_taken',
      'brand_required',
      'catalogue_filter_value_unknown',
      'catalogue_scope_invalid',
      'catalogue_scope_required',
      'catalogue_variant_missing',
      'category_automatic_only',
      'chassis_number_identity_fixed',
      'chassis_number_requires_configuration',
      'chassis_number_requires_make',
      'coded_field_locked',
      'coded_field_required',
      'coded_fields_required',
      'colleague_cannot_act_there',
      'configuration_already_linked',
      'configuration_build_not_permitted',
      'configuration_held_by_another_host',
      'configuration_held_by_stock_item',
      'configuration_mode_fixed',
      'configuration_mode_not_allowed',
      // KAN-955 — a stock car needs brand and model.
      'configuration_needs_brand_and_model',
      // KAN-862 PR-3: «VIN eintragen» — Vehicle checks the VIN it is given.
      'vin_invalid',
      'configuration_plate_required',
      'configuration_vin_differs',
      'configuration_vin_through_workshop',
      // KAN-935 — the VIN entered on a workshop order is corrected there.
      'configuration_vin_corrected_in_workshop',
      'configuration_vin_correction_unfinished',
      'contact_group_inactive',
      'contact_group_not_enabled',
      'contact_group_read_only',
      'contact_group_unknown',
      'cursor_invalid',
      'field_not_sortable',
      'filter_malformed',
      'invalid_filter_value',
      // KAN-928 — «Kontakt zuordnen» while an open contract carries the valuation.
      'open_contract_carries_it',
      'operator_not_allowed',
      'sort_malformed',
      'unknown_field',
      'contact_group_assignment_exists',
      'customer_role_credit_blocked',
      'customer_role_blocked',
      'contact_block_reason_required',
      'contact_role_exists',
      'customer_role_required',
      'customer_role_not_permitted',
      'support_session_already_open',
      'support_session_ended',
      'support_target_not_active',
      'support_target_platform_admin',
      'support_target_platform_tenant',
      'platform_admin_outside_platform_tenant',
      'platform_tenant_holds_staff_only',
      'platform_group_holds_no_dealer',
      'platform_tenant_holds_no_entitlements',
      'support_target_self',
      'contact_do_not_contact',
      'contact_tag_exists',
      'discount_exceeds_price',
      'discount_suppressed_on_used_vehicle',
      'duplicate_connection',
      'email_already_on_contact',
      'external_id_taken',
      'invalid_new_price',
      'invalid_type_approval_number',
      'last_usable_contact_point',
      'legacy_sale',
      'logo_dimensions_too_large',
      'logo_file_too_large',
      'logo_format_jpeg',
      'logo_format_unsupported',
      'logo_png_damaged',
      'logo_svg_entities',
      'logo_svg_invalid',
      'logo_too_many_pixels',
      'logo_too_small',
      'merged_party_row',
      'missing_config_fields',
      'missing_containers',
      'missing_price',
      'missing_vehicle',
      'no_catalogue_variant',
      'no_fields',
      'no_provider_connection',
      'no_signed_contract',
      'not_active',
      'nul_character',
      'offer_already_contracted',
      'offer_cancelled',
      // KAN-928 PR-2 — «Wieder öffnen» / «Löschen» on a cancelled offer.
      'offer_has_contract_record',
      'offer_not_cancelled',
      // KAN-928 — «Wieder öffnen» on a cancelled contract.
      'contract_not_cancelled',
      'contract_signed_before_cancel',
      // KAN-1047 — «Dokument erzeugen» on a cancelled contract.
      'contract_cancelled',
      'page_invalid',
      'passkey_key_not_accepted',
      'passkey_not_verified',
      'pending_contract_carries_it',
      'phone_already_on_contact',
      'photo_not_an_image',
      'photo_too_large',
      'price_not_positive',
      'primary_unset_directly',
      'provider_code_already_mapped',
      // KAN-1693 — no purchase while the Betrieb has no VAT rate.
      'purchase_requires_vat_rate',
      'purchase_requires_vin',
      'purchase_vin_mismatch',
      // KAN-465 — the purchase booking's supplier contact.
      'supplier_contact_merged',
      'supplier_contact_unknown',
      'supplier_role_missing',
      'signed_contract_carries_it',
      'sort_field_unknown',
      'stamp_too_recent',
      'vehicle_kind_unknown_to_provider',
      // KAN-208 — the standard-text library and the documents that print it.
      'standard_text_always_on',
      'standard_text_category_mismatch',
      'standard_text_code_target_mismatch',
      'standard_text_code_unknown',
      'standard_text_exists',
      'standard_text_not_an_override',
      'standard_text_placeholder_invalid',
      'standard_text_placeholder_unresolved',
      'standard_text_seed_language_missing',
      'standard_text_seed_not_shipped',
      'standard_text_slot_unknown',
      'standard_text_target_required',
      'standard_text_target_unknown',
      'standard_text_template_id_required',
      'standard_text_template_whatsapp_only',
      'too_many_images',
      // KAN-746 — a chassis-number trade-in comes with its configuration.
      'trade_in_chassis_number_requires_configuration',
      // KAN-574 — a valuation names its car; a trade-in is a car.
      'trade_in_valuation_names_no_car',
      // KAN-1786 — a valuation of another car than the deal's trade-in car.
      'trade_in_valuation_other_car',
      // KAN-955 — a contract's confirmation takes the trade-in into stock.
      'trade_in_needs_brand_and_model',
      'ui_translation_blank',
      'ui_translation_placeholders_changed',
      'unknown_fields',
      'unrecognised_identifier',
      'use_deactivate_endpoint',
      'valuation_expired',
      // KAN-928 — «Kontakt zuordnen» on a valuation that names one.
      'valuation_has_contact',
      'valuation_names_no_car',
      // KAN-928 — «Kontakt zuordnen» on a used valuation.
      'valuation_used',
      // KAN-253 — «Verwendung aufheben».
      'valuation_not_used',
      'vehicle_label_follows_configuration',
      // KAN-1310 — nor another colour or body than its configuration's.
      'exterior_colour_follows_configuration',
      'body_style_follows_configuration',
      // KAN-1292 — a stock car's name is never blank.
      'vehicle_label_blank',
      'vehicle_left_stock',
      'vehicle_not_purchased',
      // KAN-1587 — another contract holds the car (with its number, or `…_unnamed`).
      'vehicle_reserved',
      'vin_already_in_stock',
      // KAN-1263 — «Letzte MFK» is never in the future.
      'last_mfk_date_in_future',
      'wagenbuch_closed',
      // KAN-204 — Locations and the holiday calendars.
      'bank_account_used_by_location',
      'closure_period_inverted',
      'last_active_location',
      'location_address_incomplete',
      'location_canton_not_swiss',
      'location_canton_required',
      'location_code_immutable',
      'location_code_taken',
      'location_geo_incomplete',
      'location_inactive',
      'location_postal_code_invalid',
      'location_validity_inverted',
      'unknown_bank_account',
      'unknown_holiday_calendar',
      'year_out_of_range',
      // KAN-467 — recording and ending a Kontrollschild.
      'plate_already_ended',
      'plate_already_on_vehicle',
      'plate_canton_invalid',
      'plate_current_on_other_vehicle',
      'plate_invalid',
      'plate_move_and_wechselschild',
      'plate_move_before_start',
      'plate_validity_invalid',
      'plate_wechselschild_not_possible',
      // KAN-207 — number ranges.
      'number_location_code_missing',
      'number_pattern_invalid',
      'number_pattern_location_code_missing',
      'number_pattern_location_unavailable',
      'number_pattern_reset_needs_year',
      'number_pattern_too_long',
      'number_range_counter_too_short',
      'number_range_exhausted',
      'number_range_frozen',
      'number_range_reason_required',
      'number_range_start_out_of_range',
      // KAN-805 — the settings store.
      'setting_location_inactive',
      'setting_value_above_maximum',
      'setting_value_below_minimum',
      'setting_value_language',
      'setting_value_no_longer_valid',
      'setting_value_not_a_choice',
      'setting_value_not_a_divisor',
      'setting_value_not_a_number',
      'setting_value_not_a_switch',
      'setting_value_not_a_text',
      'setting_value_text_length',
      'setting_value_too_large',
      'setting_value_too_many_decimals',
      'setting_value_wrong_field',
      // KAN-806 — a rule across two settings; labour rates.
      'setting_choice_requires_setting',
      'setting_required_by_choice',
      // KAN-808 — a number that is a multiple of another (O7 of O6).
      'setting_not_a_multiple_of_setting',
      'setting_no_longer_divides_setting',
      'labour_category_member_exists',
      'labour_category_user_cannot_act_here',
      'labour_rate_agreement_already_withdrawn',
      'labour_rate_agreement_end_follows',
      'labour_rate_agreement_end_has_no_amount',
      'labour_rate_agreement_exists_on_date',
      'labour_rate_agreement_in_use',
      'labour_rate_agreement_nothing_to_end',
      'labour_rate_already_withdrawn',
      'labour_rate_amount_invalid',
      'labour_rate_category_inactive',
      'labour_rate_category_name_language',
      'labour_rate_category_name_length',
      'labour_rate_category_name_taken',
      'labour_rate_entry_basis_changed',
      'labour_rate_exists_on_date',
      'labour_rate_in_use',
      'labour_rate_location_inactive',
      'labour_rate_starts_in_the_past',
      'labour_rates_entry_basis_not_set',
      'labour_rate_agreement_contact_merged',
      // KAN-808 — the planner's resources and lists (S7).
      'planning_list_entry_in_use',
      'planning_list_entry_name_taken',
      'planning_list_entry_unknown',
      'planning_location_inactive',
      'planning_person_already_a_resource',
      'planning_person_not_in_dealership',
      'planning_person_only',
      'planning_workplace_name_taken',
      'planning_workplace_only',
      // KAN-1872 — the Betrieb's fixed breaks, pattern templates and people's working patterns; KAN-1873 — absence categories.
      'worktime_absence_category_fixed',
      'worktime_absence_in_the_past',
      'worktime_absence_inside_holidays',
      'worktime_absence_not_open',
      'worktime_absence_not_your_team',
      'worktime_absence_overlaps',
      'worktime_absence_own_decision',
      'worktime_absence_period_invalid',
      'worktime_break_invalid',
      'worktime_category_in_use',
      'worktime_category_inactive',
      'worktime_category_name_taken',
      'worktime_full_week_empty',
      'worktime_name_taken',
      'worktime_pattern_date_taken',
      'worktime_pattern_frozen',
      'worktime_pattern_invalid',
      'worktime_pattern_starts_before_today',
      'worktime_person_not_in_dealership',
      'worktime_refusal_reason_required',
      'worktime_template_unknown',
      // KAN-808 PR-1c — the planner's bookings and rules (section 3.8; ADR-221).
      'planning_booking_needs_a_resource',
      'planning_booking_needs_reference',
      'planning_booking_released',
      'planning_car_at_another_workplace',
      'planning_interval_invalid',
      'planning_note_too_long',
      'planning_person_twice_on_job',
      'planning_resource_inactive',
      'planning_resources_at_several_locations',
      'planning_setting_not_set',
      'planning_slot_length_fixed',
      'planning_time_off_grid',
      'planning_warnings_unconfirmed',
      'planning_work_needs_job_and_vehicle',
      'planning_work_needs_one_workplace',
      'planning_workplace_taken',
      // KAN-523 — the plate a sold car leaves with, at «Rechnung anfordern».
      'invoice_plate_vehicle_unknown',
      // KAN-539 — «Rechnung anfordern» once per contract.
      'invoice_already_requested',
      // KAN-1566 — «Eintausch ist da» and taking it back.
      'contract_not_confirmed',
      'no_trade_in',
      'trade_in_already_received',
      'trade_in_not_received',
      'trade_in_received_not_by_seller',
      // KAN-146 — a purchase booked once, and «Einkauf stornieren».
      'purchase_already_booked',
      'purchase_not_booked',
      'purchase_storno_invoice_requested',
      'purchase_storno_left_stock',
      'source_ref_reserved',
      // KAN-572 — only a trade-in's car can go back to its contact.
      'storno_return_not_trade_in',
      // KAN-926 — «Zustand ändern» along PRD-Stock K-11 only, with a reason.
      'condition_change_needs_reason',
      'condition_change_not_allowed',
      'condition_unchanged',
      // KAN-536 — a trade-in is bought under the VIN its contract holds.
      'trade_in_vin_differs',
      'vehicle_merge_in_progress',
      // KAN-524 — merging two vehicle records (FR-V-12).
      'vehicle_merge_same_record',
      'vehicle_merge_both_in_stock',
      'vehicle_merge_vin_into_chassis_number',
      // KAN-680 — a vehicle merge's kept copy stays as history.
      'vehicle_merged_party_row',
      // KAN-557 — «VIN korrigieren».
      'vehicle_merged',
      'vehicle_vin_changed',
      'vin_belongs_to_other_vehicle',
      // KAN-735 — an unpublish the marketplace would never receive.
      'marketplace_connection_disabled',
      // KAN-1265 PR 6 — «Nicht inserieren» on a car that is listed.
      'not_for_listing_while_listed',
      // KAN-1265 PR 9a — «Bestellung erfassen» on a car bought, or on a trade-in.
      'order_purchase_booked',
      'order_trade_in',
      // KAN-1265 PR 12 — keys, tyres or condition changed on a car not bought.
      'take_over_needs_purchase',
      // KAN-1265 PR 13a — «Später weitermachen» on a car bought, or one that left stock.
      'purchase_draft_purchase_booked',
      'purchase_draft_left_stock',
      // KAN-926 — «Löschen» of a pipeline car that something still holds.
      'stock_item_delete_left_stock',
      'stock_item_delete_bought',
      'stock_item_delete_reserved',
      'stock_item_delete_contract_live',
      'stock_item_delete_listed',
      'stock_item_delete_ledger',
      'stock_item_delete_purchase_draft',
      // KAN-926 — a deal's car that was deleted in Stock.
      'vehicle_removed_from_stock',
      // KAN-723 — a VIN a merged duplicate still carries.
      'vin_names_merged_vehicle',
      'vin_correction_left_stock',
      'vin_correction_needs_vehicle',
      'vin_unchanged',
      // KAN-667 — a stocked car's VIN is corrected on the stock car, not on the Vehicle 360.
      'vin_change_needs_vin_correction',
      // KAN-552 — the valuation's provider quote, and a valuation built on one.
      'not_entitled',
      // KAN-933 — the provider's own 403 on the quote, apart from a licence row that sent nothing.
      'provider_refused',
      'provider_unavailable',
      'provider_cannot_value',
      'provider_quote_required',
      'provider_quote_mismatch',
      'provider_quote_stale',
      'provider_quote_inputs_missing',
      'provider_not_configured',
      // KAN-588 — a staff caption refresh on a provider without a vocabulary.
      'provider_has_no_captions',
      // KAN-604 — the secrets manager refused a connection secret write or delete.
      'secrets_backend_failed',
      // KAN-603 — this deployment has no secret store at all.
      'secret_store_not_configured',
      // KAN-602 — a credential the connection's provider does not use is refused.
      'secret_slot_not_used_by_provider',
      // KAN-222 — a connection bound to a location (FR-A-21), and the usage period (FR-A-23).
      'location_binding_needs_tenant',
      'location_binding_not_supported',
      'unknown_location',
      'usage_period_reversed',
      'usage_period_too_long',
      // KAN-741 — a sandbox connection to a provider without test access, and
      // a provider flipped to «no sandbox» while sandbox connections remain.
      'provider_has_no_sandbox',
      'provider_sandbox_connections_exist',
      // KAN-1799 — «Verbindung testen» on a connection whose provider has no check (a marketplace, a mailbox).
      'connection_test_not_available',
      // KAN-796 — the KAN-217 send route: integration's delivery refusals …
      'recipient_refused',
      'channel_not_offered',
      'whatsapp_template_not_approved',
      'message_invalid',
      // … and Sales' send of a document.
      'document_has_no_contact',
      // KAN-1695 — a draft offer's document is a preview: it has no number yet.
      'offer_not_generated',
      'whatsapp_text_fixed',
      'message_text_missing',
      // KAN-810 — the workshop order, its jobs and positions.
      'service_order_cancel_reason_required',
      'service_order_clock_has_run',
      'service_order_contact_blocked',
      'service_order_contact_merged',
      'service_order_frozen',
      'service_order_job_accepted',
      'service_order_job_already_answered',
      // KAN-866 — the order's responsible advisor.
      'service_order_advisor_not_acting',
      // KAN-811 — the customer's answer per job.
      'service_order_answer_empty',
      'service_order_answer_hours_billed_required',
      'service_order_answer_job_twice',
      'service_order_answer_note_required',
      'service_order_answer_note_too_long',
      'service_order_job_clocked_confirm',
      'service_order_job_stopped',
      // KAN-1005 PR-6 — a no on an «Ergänzung» already taken over; a copy edited to no more than accepted.
      'service_order_addition_taken_over',
      'service_order_addition_not_more',
      // KAN-862 — a car before its VIN (ADR-242).
      'service_order_car_twice',
      'service_order_configuration_has_vin',
      'service_order_configuration_held',
      'service_order_configuration_not_identified',
      'service_order_plate_required',
      'service_order_vin_missing',
      'service_order_vin_present',
      'service_order_vin_orders_changed',
      'service_order_vin_car_here',
      'service_order_vin_entry_unfinished',
      'service_order_car_changed',
      // KAN-935 — «VIN korrigieren» on the order.
      'service_order_vin_correction_no_vin',
      'service_order_vin_not_entered_here',
      'service_order_vin_correction_car_not_here',
      'service_order_vin_correction_orders_together',
      'service_order_vin_correction_other_make',
      'service_order_vin_correction_ready_for_billing',
      // KAN-814 — the technician's clock and «done» on a position.
      'service_order_clock_car_not_here',
      'service_order_clock_job_not_accepted',
      'service_order_clock_not_running',
      'service_order_clock_person_not_acting',
      'service_order_clock_position_done',
      // KAN-814 part 3 — correcting a clock (decision 81, checks 30, 31).
      'service_order_clock_another_day',
      'service_order_clock_before_arrival',
      'service_order_clock_changed',
      'service_order_clock_corrector_not_acting',
      'service_order_clock_end_before_start',
      'service_order_clock_in_future',
      'service_order_clock_overlap',
      'service_order_clock_reason_required',
      'service_order_clock_running',
      'service_order_clock_unchanged',
      'service_order_position_already_done',
      'service_order_position_colleague_clocked',
      'service_order_position_done',
      'service_order_position_not_done',
      'service_order_position_not_labour',
      // KAN-1005 (ruling 211) — the desk finishes for a technician: «Erledigt für», «Zeit nachtragen».
      'service_order_technician_not_acting',
      'service_order_desk_user_not_acting',
      'service_order_clock_outside_stay',
      'service_order_clock_added_reason_required',
      'service_order_position_reason_required',
      // KAN-964 (ruling 207) — «Rechnungsbereit» taken back.
      'service_order_not_released_for_billing',
      'service_order_billing_invoiced',
      'service_order_billing_take_back_reason_required',
      'service_order_billing_taker_not_acting',
      // KAN-964 criterion 7 — the package cannot name the car (a dangling vehicle record).
      'service_order_billing_vehicle_record_missing',
      // KAN-815 — the quality check at the desk (section 3.6, checks 33, 34).
      'service_order_check_failed_open',
      'service_order_check_not_needed',
      'service_order_check_passed_holds',
      'service_order_check_note_required',
      'service_order_check_work_not_done',
      'service_order_checker_clocked',
      'service_order_checker_not_acting',
      // KAN-813 — «Fahrzeug ist da» and the stay of the car.
      'service_stay_car_already_here',
      'service_stay_car_changed',
      'service_stay_mileage_invalid',
      'service_stay_text_too_long',
      // KAN-817 — the one gate for «the car leaves»: the handover and «Fahrzeug geht: festhalten».
      'service_stay_car_not_here',
      'service_stay_departure_car_changed',
      'service_stay_departure_before_arrival',
      'service_stay_departure_in_future',
      'service_stay_departure_time_without_zone',
      'service_stay_held_by_other_order',
      'service_stay_key_not_handed_over',
      'service_stay_no_driver',
      'service_stay_order_not_cancelled',
      'service_stay_order_not_ready_for_billing',
      'service_stay_payment_already_corrected',
      'service_stay_payment_amount_invalid',
      'service_stay_payment_below_total',
      'service_stay_payment_correction_reason_required',
      'service_stay_payment_not_asked',
      'service_stay_payment_not_recorded',
      'service_stay_payment_taker_not_acting',
      'service_stay_taker_is_company',
      'service_stay_taker_name_required',
      'service_order_job_name_required',
      'service_order_job_time_clocked',
      'service_order_labour_category_unknown',
      'service_order_labour_rate_missing',
      // KAN-964 PR-4 — the article on the job.
      'service_order_article_inactive',
      'service_order_article_price_missing',
      'service_order_article_unknown',
      'service_order_position_incomplete',
      'service_order_position_time_clocked',
      'service_order_price_negative',
      'service_order_price_too_many_decimals',
      'service_order_time_not_positive',
      'service_order_time_too_many_decimals',
      'service_order_time_unit_changed',
      'service_order_vat_rate_not_set',
      'service_order_vehicle_not_identified',
      // KAN-812 — the order in the planner: the appointment, work booked, «Nicht erschienen».
      'service_order_appointment_invalid',
      'service_order_appointment_needs_resource',
      'service_order_appointment_order',
      'service_order_job_not_bookable',
      'service_order_no_show_already_marked',
      'service_order_no_show_car_here',
      'service_order_no_show_no_appointment',
      'service_order_no_show_too_early',
      // KAN-818 — the service catalogue and «from the catalogue» on a job.
      'service_package_article_inactive',
      'service_package_article_price_missing',
      'service_package_article_quantity_required',
      'service_package_article_quantity_unfit',
      'service_package_article_required',
      'service_package_article_unknown',
      'service_package_inactive',
      'service_package_labour_category_required',
      'service_package_labour_category_unknown',
      'service_package_labour_rate_missing',
      'service_package_labour_time_not_positive',
      'service_package_labour_time_required',
      'service_package_labour_time_too_many_decimals',
      'service_package_name_language',
      'service_package_name_required',
      'service_package_name_taken',
      'service_package_name_too_long',
      'service_package_position_incomplete',
      'service_package_position_text_required',
      'service_package_position_text_too_long',
      'service_package_time_unit_changed',
      // KAN-1667 — the «Schnellwahl» of the service catalogue.
      'service_quick_choice_named_twice',
      'service_quick_choice_package_inactive',
      'service_quick_choice_package_unknown',
      'service_quick_choice_too_many',
      // KAN-816 — «Rechnungsbereit», the time to bill, the order's payment terms.
      'service_order_not_ready_for_billing',
      'service_order_payment_terms_locked',
      'service_order_position_time_to_bill_chosen',
      'service_order_time_to_bill_chosen',
      'service_order_time_to_bill_job_not_billed',
      'service_order_time_to_bill_minutes_invalid',
      'service_order_time_to_bill_minutes_required',
      'service_order_time_to_bill_no_failed_check',
      'service_order_time_to_bill_nothing_clocked',
      'service_order_time_to_bill_not_by_time',
      'service_order_time_to_bill_not_chosen',
      // KAN-963 — Parts: the one rule for every field (quantity, price, date, «far above»).
      'parts_date_in_the_past',
      'parts_date_too_far_ahead',
      'parts_list_entry_name_taken',
      'parts_price_below_zero',
      'parts_price_too_large',
      'parts_price_too_precise',
      'parts_quantity_far_above',
      'parts_quantity_not_above_zero',
      'parts_quantity_not_whole',
      'parts_quantity_too_large',
      'parts_quantity_too_precise',
      // KAN-963 — what Parts keeps about a supplier: only for a business holding the role.
      'parts_supplier_business_required',
      'parts_supplier_role_required',
      // KAN-963 — the article: what a save is refused for, and a unit or group still in use.
      'parts_article_double',
      'parts_article_field_required',
      'parts_article_group_unknown',
      'parts_article_number_blank',
      'parts_article_number_taken',
      'parts_article_supplier_unknown',
      'parts_list_entry_in_use',
      // KAN-963 (rulings 213, 219) — the default article group goes only after another is the default.
      'parts_article_group_is_default',
      'parts_purchase_unit_content_not_above_one',
      'parts_purchase_unit_incomplete',
      'parts_supplier_number_blank',
      'parts_supplier_number_twice',
      'parts_unit_unknown',
      // KAN-1018 (ruling 235): «takes decimals» off while articles in the unit hold a fraction.
      'parts_unit_fractions_held',
      // KAN-963 — the article per location: the shelf (storage place, minimum and target, a
      // location named once, «in the house» never on the shelf) and its prices (P7's basis, the
      // other side without a VAT rate (KAN-1268), «Listenpreis bestätigen», ruling 220).
      'parts_in_house_stock_article',
      'parts_level_below_zero',
      'parts_list_price_missing',
      'parts_location_twice',
      'parts_price_entry_basis_required',
      'parts_vat_rate_not_set',
      'parts_storage_place_required',
      'parts_target_below_minimum',
      // KAN-963 — successor, alternatives and merging two articles (decisions 121, 178; ruling 205).
      'parts_alternative_add_and_remove',
      'parts_alternative_itself',
      'parts_alternative_unknown',
      'parts_article_merge_itself',
      'parts_article_merge_needs_parts',
      'parts_article_merge_retry',
      'parts_article_merge_units_differ',
      'parts_article_merged',
      'parts_successor_cycle',
      'parts_successor_itself',
      'parts_successor_unknown',
      // KAN-1006 — a part bought for an order: «Bestellt», «eingegangen», zurückgenommen, a new date.
      'parts_purchase_arrival_already_taken_back',
      'parts_purchase_arrival_moved_on',
      'parts_purchase_article_in_house',
      'parts_purchase_article_inactive',
      'parts_purchase_article_unknown',
      'parts_purchase_line_without_share',
      'parts_purchase_more_than_ordered',
      'parts_purchase_nothing_on_the_way',
      'parts_purchase_order_number_invalid',
      'parts_purchase_purpose_car_changed',
      'parts_purchase_purpose_named_twice',
      'parts_purchase_quantity_below_shares',
      'parts_purchase_sequence_invalid',
      'parts_purchase_supplier_order_number_too_long',
      'parts_purchase_without_lines',
      // KAN-1006 PR-2 — the list «Teile ohne Auftrag»: «Abschreiben», «Für anderen Auftrag».
      'parts_without_order_other_article',
      'parts_without_order_other_location',
      'parts_without_order_quantity_above_list',
      'parts_write_off_reason_from_list',
      'parts_write_off_reason_required',
      'parts_write_off_reason_too_long',
      'parts_write_off_reason_unknown',
    ].map((reason) => [reason, `apiRefusal.reasons.${reason}`]),
  ),
}

/** The reasons this table translates — for its own tests. */
export const TRANSLATED_REFUSAL_REASONS: readonly string[] = Object.keys(REASON_KEYS)

/** The key of a translated `details.reason`, or null for one the bundles do not know. */
export function refusalReasonKey(reason: string): string | null {
  return Object.prototype.hasOwnProperty.call(REASON_KEYS, reason) ? REASON_KEYS[reason] : null
}

/**
 * An API refusal in the UI language (KAN-398's rule, KAN-437): a stale
 * If-Match 409 (`details.currentVersion`) and a known `details.reason` say
 * what happened; a 403 (a role's refusal), a 404 and a schema 422 (the
 * request validation's `details.errors`) say that much; anything else — a
 * business rule refused without a reason included, and an error that is not
 * the API's — is the screen's own `fallbackKey`. A response without the
 * API's error body (a gateway's 504, KAN-271) is a failed request. A request
 * nobody answered is not a refusal, and is never said to have failed
 * (`noAnswerText`). The API's English `message` is never shown: it is for logs.
 */
export function apiRefusalText(t: TFunction, err: unknown, fallbackKey: string): string {
  const noAnswer = noAnswerText(t, err)
  if (noAnswer) return noAnswer
  if (!(err instanceof ApiError)) return t(fallbackKey)
  if (err.code === 'unknown_error') return t('common.requestFailed')
  const details: Details = err.details ?? {}
  if (isStaleVersion(err)) return t('apiRefusal.staleVersion')
  if (typeof details.reason === 'string') {
    const key = refusalReasonKey(details.reason)
    if (key) return t(key, REASON_PARAMS[details.reason]?.(details, t) ?? {})
  }
  if (err.status === 403) return t('apiRefusal.forbidden')
  if (err.status === 404) return t('apiRefusal.notFound')
  if (err.status === 422 && Array.isArray(details.errors)) return t('apiRefusal.invalid')
  return t(fallbackKey)
}

/**
 * KAN-1719 (ADR-499) — a change whose outcome nobody knows, else null: the server did not answer (the
 * change may be saved), or it refused the user's second attempt because it holds the first one under
 * the same Idempotency-Key (still at work, or done with what was typed then). A screen with its own
 * words for a refusal asks this first.
 */
export function noAnswerText(t: TFunction, err: unknown): string | null {
  if (err instanceof NoAnswerError) return t(err.mayHaveWritten ? 'common.noAnswer.write' : 'common.noAnswer.read')
  return isEarlierAttempt(err) ? t('common.noAnswer.earlierAttempt') : null
}

const isEarlierAttempt = (err: unknown): boolean =>
  err instanceof ApiError && err.status === 409 && err.details?.idempotencyKey != null

/** What the user looks at again before he tries once more: a record somebody changed, or a request whose
 * outcome nobody knows. The screen offers «Neu laden» beside the words. */
export const asksToReload = (err: unknown): boolean =>
  isStaleVersion(err) || err instanceof NoAnswerError || isEarlierAttempt(err)

/** A stale If-Match refusal: a 409 that names the record's current version
 * (`app/core/concurrency.py`). Only this one offers a reload — a 409 for a
 * business rule (a phone already on the contact) is not fixed by one. */
export function isStaleVersion(err: unknown): boolean {
  return err instanceof ApiError && err.status === 409 && err.details?.currentVersion != null
}

/** The top-level body field a schema-level 422 names (`loc[1]`: `addresses` for a refused address
 * row, `iban`), or null — a refusal of the body as a whole (`['body']`) names none. */
export function refusedBodyKey(err: ApiError): string | null {
  const errors = err.details?.errors
  if (!Array.isArray(errors)) return null
  for (const entry of errors) {
    const loc = (entry as { loc?: unknown } | null)?.loc
    if (Array.isArray(loc) && loc[0] === 'body' && typeof loc[1] === 'string') return loc[1]
  }
  return null
}

/** The field a schema-level 422 names (the last body location), or null. */
export function refusedField(err: ApiError): string | null {
  const errors = err.details?.errors
  if (!Array.isArray(errors)) return null
  for (const entry of errors) {
    const loc = (entry as { loc?: unknown } | null)?.loc
    if (Array.isArray(loc) && loc[0] === 'body' && typeof loc[loc.length - 1] === 'string') return loc[loc.length - 1] as string
  }
  return null
}
