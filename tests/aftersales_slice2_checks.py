"""The index of checks of Aftersales build slice 2 (ruling 214, finding U5 of the review of
5.12.2026; slice page version 1.1, section 7: https://app.notion.com/p/42b3e79334dd81feb743de0899e0f593).

«Every check is proven by an automated test. An index in the code names for each check the
ticket that owns it and the test that proves it, and a check without an owner fails the index.»

- `OWNERS`: one row per check from 101 to 223 — the tickets that own it, copied from the
  table «Who owns which check». A check named for several tickets is proven in parts: each
  proves its share.
- `PROOFS`: per ticket and check, the tests that prove that ticket's share
  (`path::test_function`). A row is added by the pull request that builds the rule.
- `DRIVES` (KAN-1010): per check, the recorded test drives that show it on the screen on staging
  (`frontend/apps/dms/e2e-drives/`), each with what it shows and what not. A drive adds to a
  check's proofs and never stands in for them.
- `BUILT`: the tickets whose work is merged. For each of them every check it owns has a proof
  or a sentence in `NOT_THIS_TICKET` why the check has nothing to prove there (a ticket
  without a screen has no check 152).

`tests/architecture/test_aftersales_slice2_checks.py` holds the index to that, and holds `DRIVES`: a
named drive must be there, and a check a drive shows must have a proof in `PROOFS`. AS2-10 (KAN-969)
closes it: «the index complete». Checks of slice 1 that slice 2's tickets touch (5, 6, 50 to
54) are slice 1's and not in this index.

What the test cannot judge: whether a test proves the check it is named for, and whether a
ticket's share is all of its share. That is the reviewer's, with the check's sentence on the
slice page beside the test.
"""

# The thirteen tickets of the slice, in building order (section 8). AS2-13 owns no check.
TICKETS: dict[str, str] = {
    "KAN-963": "AS2-01",
    "KAN-964": "AS2-02",
    "KAN-1006": "AS2-03",
    "KAN-965": "AS2-04",
    "KAN-1007": "AS2-05",
    "KAN-966": "AS2-06",
    "KAN-967": "AS2-07",
    "KAN-1008": "AS2-08",
    "KAN-968": "AS2-09",
    "KAN-969": "AS2-10",
    "KAN-1005": "AS2-11",
    "KAN-1009": "AS2-12",
    "KAN-1010": "AS2-13",
}

FIRST_CHECK, LAST_CHECK = 101, 223

# «Every ticket with a screen or a quantity field» owns checks 152, 153 and 198: the technician
# sees no price (152, 153) and the one rule for every quantity field (198). AS2-13 builds the
# robot and has neither.
EVERY_SCREEN: tuple[str, ...] = tuple(ticket for ticket in TICKETS if ticket != "KAN-1010")

OWNERS: dict[int, tuple[str, ...]] = {
    101: ('KAN-963',),
    102: ('KAN-963',),
    103: ('KAN-964',),
    104: ('KAN-964',),
    105: ('KAN-964',),
    106: ('KAN-963', 'KAN-964',),
    107: ('KAN-963',),
    108: ('KAN-1006',),
    109: ('KAN-1006',),
    110: ('KAN-1006',),
    111: ('KAN-1006',),
    112: ('KAN-1006',),
    113: ('KAN-1006',),
    114: ('KAN-1006',),
    115: ('KAN-1006',),
    116: ('KAN-965',),
    117: ('KAN-965',),
    118: ('KAN-965',),
    119: ('KAN-965',),
    120: ('KAN-965',),
    121: ('KAN-965',),
    122: ('KAN-965',),
    123: ('KAN-965', 'KAN-966', 'KAN-967',),
    124: ('KAN-964',),
    125: ('KAN-965',),
    126: ('KAN-1006',),
    127: ('KAN-1007',),
    128: ('KAN-1006',),
    129: ('KAN-1006',),
    130: ('KAN-1006', 'KAN-1007',),
    131: ('KAN-1006',),
    132: ('KAN-1006', 'KAN-965',),
    133: ('KAN-1006',),
    134: ('KAN-1006',),
    135: ('KAN-964',),
    136: ('KAN-1005',),
    137: ('KAN-968',),
    138: ('KAN-968',),
    139: ('KAN-968',),
    140: ('KAN-968',),
    141: ('KAN-968',),
    142: ('KAN-1005',),
    143: ('KAN-1005',),
    144: ('KAN-968',),
    145: ('KAN-968',),
    146: ('KAN-968',),
    147: ('KAN-968',),
    148: ('KAN-968',),
    149: ('KAN-968',),
    150: ('KAN-1005',),
    151: ('KAN-964', 'KAN-965',),
    152: EVERY_SCREEN,
    153: EVERY_SCREEN,
    154: ('KAN-967',),
    155: ('KAN-967',),
    156: ('KAN-967',),
    157: ('KAN-967',),
    158: ('KAN-967',),
    159: ('KAN-967',),
    160: ('KAN-1007', 'KAN-967',),
    161: ('KAN-967',),
    162: ('KAN-1008',),
    163: ('KAN-966', 'KAN-1008',),
    164: ('KAN-967',),
    165: ('KAN-1008',),
    166: ('KAN-1008',),
    167: ('KAN-1008',),
    168: ('KAN-1008',),
    169: ('KAN-1008',),
    170: ('KAN-1008',),
    171: ('KAN-1008',),
    172: ('KAN-1008',),
    173: ('KAN-1008',),
    174: ('KAN-966',),
    175: ('KAN-966',),
    176: ('KAN-966',),
    177: ('KAN-966',),
    178: ('KAN-966',),
    179: ('KAN-966',),
    180: ('KAN-966',),
    181: ('KAN-968',),
    182: ('KAN-968',),
    183: ('KAN-968',),
    184: ('KAN-1007',),
    185: ('KAN-1007',),
    186: ('KAN-1007',),
    187: ('KAN-1007',),
    188: ('KAN-969',),
    189: ('KAN-1007', 'KAN-969',),
    190: ('KAN-969',),
    191: ('KAN-969',),
    192: ('KAN-969',),
    193: ('KAN-969',),
    194: ('KAN-1007',),
    195: ('KAN-969',),
    196: ('KAN-963', 'KAN-1007',),
    197: ('KAN-963',),
    198: EVERY_SCREEN,  # «far above … asked once, with the figures»; named for AS2-01 too
    199: ('KAN-969',),
    200: ('KAN-964',),
    201: ('KAN-963',),
    202: ('KAN-965',),
    203: ('KAN-965',),
    204: ('KAN-1008',),
    205: ('KAN-965', 'KAN-969',),
    206: ('KAN-965', 'KAN-1007', 'KAN-966', 'KAN-1006',),  # KAN-1006 PR-2: the write-off's number (section 3.6)
    207: ('KAN-1007',),
    208: ('KAN-1007',),
    209: ('KAN-963', 'KAN-1006', 'KAN-1007',),  # KAN-1041: the on-demand and the counted article
    210: ('KAN-968',),
    211: ('KAN-968',),
    212: ('KAN-968',),
    213: ('KAN-1005',),
    214: ('KAN-1007',),
    215: ('KAN-1009',),
    216: ('KAN-1009',),
    217: ('KAN-1009',),
    218: ('KAN-1009',),
    219: ('KAN-1009',),
    220: ('KAN-1006',),
    221: ('KAN-1009',),
    222: ('KAN-1006',),
    223: ('KAN-1006', 'KAN-965', 'KAN-1007', 'KAN-966', 'KAN-967', 'KAN-1008',),
}

# (ticket, check) -> the tests that prove this ticket's share of the check, so far. A
# frontend test is named by its file and the title of its `it(...)`.
PROOFS: dict[tuple[str, int], tuple[str, ...]] = {
    # KAN-963 PR 6: the search of decision 141.
    ("KAN-963", 101): ("tests/parts/test_kan963_article_grid.py::test_an_article_is_found_as_decision_141_says",),
    # KAN-963 PR 6: the double of decision 94.
    ("KAN-963", 102): (
        "tests/parts/test_kan963_articles.py::test_a_second_article_of_the_same_manufacturer_and_number_warns_before_it_is_saved",
    ),
    # KAN-963 PR 2 (the rule) and PR 6 (the article's pack).
    ("KAN-963", 107): (
        "tests/parts/test_field_rules.py::test_check_107_a_unit_without_decimals_refuses_one_and_a_half",
        "tests/parts/test_field_rules.py::test_check_107_a_quantity_is_a_number_above_zero",
        "tests/parts/test_kan963_articles.py::test_a_unit_without_decimals_refuses_a_pack_of_a_fraction_also_when_only_the_unit_changes",
    ),
    # KAN-963 PR 2: «far above» at the rule. KAN-963's own quantity fields (an article's pack, a
    # stock article's minimum and target) have no figure to be «far above» of before stock
    # (KAN-965) and purchasing (KAN-966) record one, so no KAN-963 screen asks it; the screens
    # whose quantities have such a figure prove it with their tickets (KAN-1078).
    ("KAN-963", 198): ("tests/parts/test_field_rules.py::test_check_198_a_quantity_far_above_is_asked_once_with_the_figures",),
    # KAN-963 PR 8: the seven article groups, once ever, «Ersatzteile» the default; it moves, and
    # the default goes only after another group is the default. KAN-963 PR 12: the article dialog
    # proposes the default (KAN-1078). An article created on demand (KAN-1006) and one created in
    # the count (KAN-1007) propose it too: their shares of check 209 (KAN-1041).
    ("KAN-963", 209): (
        "tests/parts/test_kan963_starting_article_groups.py::test_check_209_the_copy_brings_seven_groups_and_ersatzteile_is_the_default",
        "tests/parts/test_kan963_starting_article_groups.py::test_check_209_a_group_renamed_or_deleted_does_not_come_back",
        "tests/parts/test_kan963_starting_article_groups.py::test_the_default_is_deleted_only_after_another_group_was_made_the_default",
        "frontend/apps/dms/src/modules/parts/components/ArticleDialog.render.test.tsx::proposes the default group, says what is missing beside the field and sends nothing",
    ),
    # KAN-963 PR 3: the starting set of units, once ever.
    ("KAN-963", 201): ("tests/parts/test_kan963_starting_units.py::test_check_201_a_unit_removed_or_renamed_does_not_come_back",),
    # KAN-963 PR 9: a price is a new row, never a change of one (decision 107) — the article's share;
    # that a line keeps its price is KAN-964's, which builds the line.
    ("KAN-963", 106): (
        "tests/parts/test_kan963_article_prices.py::test_a_new_price_is_a_new_row_and_no_row_that_exists_changes",
    ),
    # KAN-963 PR 9: the stock article per location — storage place, minimum and target.
    ("KAN-963", 197): (
        "tests/parts/test_kan963_article_shelf.py::test_a_target_below_the_minimum_is_refused",
        "tests/parts/test_kan963_article_shelf.py::test_a_save_that_does_not_touch_minimum_and_target_leaves_them_as_they_were",
        "tests/parts/test_kan963_article_shelf.py::test_a_stock_article_without_a_storage_place_is_refused",
    ),
    # KAN-963 PR 10: the old number's search names the successor; alternatives are linked both ways.
    # How many of the old one are on hand, and «offered when not free», need the shelf (KAN-1007).
    ("KAN-963", 196): (
        "tests/parts/test_kan963_article_links.py::test_check_196_the_old_number_finds_the_article_and_names_its_successor",
        "tests/parts/test_kan963_article_links.py::test_alternatives_are_read_both_ways_and_belong_to_the_save_that_names_them",
    ),
    # KAN-963 PR 9, at the API so far: the article's read carries no price for the technician (152)
    # and no purchase price without «see purchase prices and cost» (153). The screens of «Teile»
    # add theirs with the screens PR.
    ("KAN-963", 152): (
        "tests/parts/test_kan963_article_prices.py::test_the_technician_reads_no_price_at_all",
        # KAN-963 PR 12: the article's page (T3) shows the technician no price.
        "frontend/apps/dms/src/modules/parts/pages/ArticleDetailPage.render.test.tsx::check 152: the technician, refused the article, sees no price",
        # KAN-963 PR 15: the suppliers (T14) and the supplier (T15) show the technician no price.
        "frontend/apps/dms/src/modules/parts/pages/SuppliersListPage.render.test.tsx::check 152: the technician, refused the suppliers, sees no price",
        "frontend/apps/dms/src/modules/parts/pages/SupplierDetailPage.render.test.tsx::check 152: the technician, refused the supplier, sees no price",
        # KAN-963 PR 16: the Parts section on a supplier contact shows the technician nothing.
        "frontend/apps/dms/src/modules/contact/components/contact-detail/supplierPartsSection.render.test.tsx::check 152: a user Parts refuses (the technician) sees no section and no error",
        # KAN-1076 (T2, KAN-963's screen): the export of the selected articles carries no price.
        "frontend/apps/dms/src/modules/parts/pages/ArticlesListPage.countsExport.render.test.tsx::exports and prints the selected rows in the columns shown, with no price",
    ),
    # A sales price proposed from the purchase price and the markup counts as cost.
    ("KAN-963", 153): (
        "tests/parts/test_kan963_article_prices.py::test_a_reader_without_the_right_gets_no_purchase_price_and_the_rest",
        "tests/parts/test_kan963_article_prices.py::test_without_the_right_no_sales_price_worked_out_from_the_purchase_price",
        # KAN-963 PR 11: the article's page (T3) shows no purchase price where the API sends none.
        "frontend/apps/dms/src/modules/parts/pages/ArticleDetailPage.render.test.tsx::check 153: without the right the API sends no purchase block, and the page shows no purchase price",
        # KAN-963 PR 12: the article dialog (T4) offers no purchase price to such a reader.
        "frontend/apps/dms/src/modules/parts/components/ArticleDialog.render.test.tsx::check 153: a reader without «see purchase prices» is offered no purchase price",
        # KAN-963 PR 15: T15's articles grid shows no price to anyone.
        "frontend/apps/dms/src/modules/parts/pages/SupplierDetailPage.render.test.tsx::«Artikel» lists his articles, each opening its page, the tab in the URL",
    ),
    # KAN-964 PR-4: the article position — the proposal in the order of decision 105 with its
    # source (103, 104), net or with VAT as P7 keeps it (105), a line keeps its price (106, the
    # line's share), the package's article lines and total (135), «in the house» (200).
    ("KAN-964", 103): (
        "tests/aftersales/test_kan964_article_position.py::test_check_103_a_new_line_proposes_the_price_by_hand_then_the_list_price_then_purchase_and_markup",
        "tests/aftersales/test_kan964_article_position.py::test_check_103_without_any_price_the_field_stays_empty_and_the_advisor_types",
    ),
    ("KAN-964", 104): (
        "tests/aftersales/test_kan964_article_position.py::test_check_104_purchase_price_ten_and_a_markup_of_forty_percent_propose_fourteen",
    ),
    ("KAN-964", 105): (
        "tests/aftersales/test_kan964_article_position.py::test_check_105_a_list_price_of_one_hundred_is_net_or_gross_as_p7_keeps_it",
    ),
    ("KAN-964", 106): (
        "tests/aftersales/test_kan964_article_position.py::test_check_106_a_new_price_on_the_article_changes_no_line_that_exists",
    ),
    ("KAN-964", 135): (
        "tests/aftersales/test_kan964_article_position.py::test_check_135_the_package_lists_the_article_lines_and_order_and_package_total_the_same",
    ),
    ("KAN-964", 200): (
        "tests/aftersales/test_kan964_article_position.py::test_check_200_an_in_house_line_carries_the_purchase_price_as_cost_and_does_not_stop_rechnungsbereit",
    ),
    # KAN-964 PR-4, at the API: an article line's cost and a price worked out from the purchase
    # price are left out without «see purchase prices and cost». PR-5: D13 shows the purchase price
    # and D17 the cost only where the server sent them.
    ("KAN-964", 153): (
        "tests/aftersales/test_kan964_article_position.py::test_check_153_without_see_purchase_prices_the_order_shows_no_cost_and_no_price_from_the_purchase_price",
        "frontend/apps/dms/src/modules/aftersales/components/order-detail/PositionDialog.article.render.test.tsx::check 153: the purchase price shows only when the server sends it",
        "frontend/apps/dms/src/modules/aftersales/components/order-detail/PositionDialog.article.render.test.tsx::check 153: without the right, no purchase price is shown",
        "frontend/apps/dms/src/modules/aftersales/components/order-detail/PositionDialog.article.render.test.tsx::lists the article lines with number, quantity in the unit, price and its source; no cost without the right",
        "frontend/apps/dms/src/modules/aftersales/components/order-detail/PositionDialog.article.render.test.tsx::check 153: the cost shows where the server sent it, «Einstand fehlt» when none was kept",
        # KAN-964 PR-6: the catalogue's article rows and search carry no price and no cost at all.
        "tests/aftersales/test_kan964_package_articles.py::test_the_catalogue_searches_the_betriebs_active_articles_and_only_its_writer_may",
        "frontend/apps/dms/src/modules/admin/pages/ServicePackagesPage.render.test.tsx::check 151: a package holds an article with its quantity",
    ),
    # KAN-964 PR-5: D13 and D17 read the order, which the technician is refused.
    ("KAN-964", 152): (
        "tests/aftersales/test_kan964_article_position.py::test_check_152_the_technician_reads_neither_the_order_nor_its_article_search",
        # KAN-964 PR-7: P7 on the phone shows the part without a price.
        "tests/aftersales/test_kan964_package_articles.py::test_check_124_the_job_on_the_phone_lists_its_parts_with_number_and_quantity_and_no_price",
        "frontend/apps/dms/src/modules/aftersales/components/order-detail/PositionDialog.article.render.test.tsx::check 152: the technician, refused the order, sees no price on «Teile»",
    ),
    # KAN-964 PR-6 (criterion 5): a package with an article puts the article position onto the job
    # with its quantity and the price of that day — this ticket's share of check 151; «held only
    # when the job is accepted» is KAN-965's, which builds the hold.
    ("KAN-964", 151): (
        "tests/aftersales/test_kan964_package_articles.py::test_check_151_a_package_puts_the_article_onto_the_job_with_its_quantity_and_the_price_of_that_day",
        "tests/aftersales/test_kan964_package_articles.py::test_check_151_an_article_without_a_price_or_inactive_since_refuses_the_whole_package",
        "frontend/apps/dms/src/modules/admin/pages/ServicePackagesPage.render.test.tsx::check 151: a package holds an article with its quantity",
    ),
    # KAN-964 PR-7 (criterion 6, P7): the job on the phone lists its parts with number and quantity
    # and no price. «State and place» are KAN-1006's and KAN-965's, which build them.
    ("KAN-964", 124): (
        "tests/aftersales/test_kan964_package_articles.py::test_check_124_the_job_on_the_phone_lists_its_parts_with_number_and_quantity_and_no_price",
        "frontend/apps/dms/src/modules/aftersales/pages/WorkshopPhone.render.test.tsx::check 124: the job lists its parts with number and quantity, never a price",
    ),
    # KAN-964, check 198: D13's quantity is not asked «far above» on the line (Q1, default (a) while
    # Anto has not answered): it is asked when booking out against the line (AS2-04, KAN-965).
    # KAN-964 PR-6: a package's article quantity is not asked «far above» either: ruling 200 measures
    # each screen against its own figure, and a package has none (nothing is needed, held or on the
    # shelf yet); the quantity follows Parts' one rule for a quantity (`check_quantity`, tested in
    # `test_criterion_5_refusals`).
    # KAN-1005 PR-1: the answer keeps its lines; a job with an answer is removed, never deleted;
    # the database refuses a change.
    ("KAN-1005", 213): (
        "tests/aftersales/test_kan1005_answer_keeps_its_lines.py::test_check_213_the_answer_keeps_every_line_of_the_job_as_it_stood",
        "tests/aftersales/test_kan1005_answer_keeps_its_lines.py::test_check_213_the_order_still_shows_what_was_answered_after_quantity_and_price_changed",
        "tests/aftersales/test_kan1005_answer_keeps_its_lines.py::test_check_213_deleting_a_declined_job_marks_it_removed_with_its_answers",
        "tests/aftersales/test_kan1005_answer_keeps_its_lines.py::test_check_213_an_answer_and_its_lines_cannot_be_changed_directly_in_the_database",
    ),
    # KAN-1005 PR-6: an asked addition is its own job «Ergänzung n» (D3 = A); a line costing more is
    # asked there as a whole (Anto's D4 = B and follow-up A).
    ("KAN-1005", 136): (
        "tests/aftersales/test_kan1005_additions.py::test_check_136_a_line_costing_more_than_accepted_is_asked_as_a_whole_and_only_its_addition_waits",
        "tests/aftersales/test_kan1005_additions.py::test_check_136_a_yes_takes_the_change_over_into_the_line_in_place",
        "tests/aftersales/test_kan1005_additions.py::test_check_136_a_no_leaves_the_accepted_line",
        "tests/aftersales/test_kan1005_additions.py::test_check_136_a_new_line_joins_the_open_addition_and_a_later_one_opens_the_next_number",
        "tests/aftersales/test_kan1005_additions.py::test_check_136_a_number_is_never_reused_after_its_job_was_deleted",
        "tests/aftersales/test_kan1005_additions.py::test_check_136_a_package_onto_an_accepted_job_lands_on_its_addition",
        "frontend/apps/dms/src/modules/aftersales/components/order-detail/Additions.render.test.tsx::shows an «Ergänzung» job by its number and the job it adds to",
        "frontend/apps/dms/src/modules/aftersales/components/order-detail/Additions.render.test.tsx::an «Ergänzung» answered yes whose changed lines were taken over says so",
        # KAN-964 PR-6 (criterion 4): with article lines — a package with an article on an accepted job.
        "tests/aftersales/test_kan964_package_articles.py::test_check_136_a_package_with_an_article_on_an_accepted_job_lands_on_its_ergaenzung",
    ),
    # KAN-1005 PR-6: paying less never resets; the line's total decides (D4 = B).
    ("KAN-1005", 142): (
        "tests/aftersales/test_kan1005_additions.py::test_check_142_paying_less_never_resets_and_back_up_to_the_agreed_total_is_no_addition",
        "tests/aftersales/test_kan1005_additions.py::test_check_142_d4_the_lines_total_decides_never_quantity_or_unit_price_alone",
        # KAN-964 PR-6 (criterion 4): with article lines — lower, back again, removed.
        "tests/aftersales/test_kan964_package_articles.py::test_check_142_a_lower_quantity_and_back_again_on_an_accepted_article_line_asks_nothing",
    ),
    # KAN-1005 PR-6: a higher price on an accepted line, asked as a whole (D4 follow-up A).
    ("KAN-1005", 143): (
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_higher_price_is_asked_as_a_whole_and_the_line_is_billed_as_accepted_until_the_yes",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_second_change_updates_the_open_copy",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_changed_back_the_copy_is_withdrawn_and_the_empty_addition_removed",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_after_a_yes_the_agreed_total_is_the_taken_over_line",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_change_asked_moves_the_orders_version",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_gross_price_is_compared_by_its_total",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_job_stopped_with_the_hours_billed_withdraws_its_open_copy_and_can_be_billed",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_declined_job_withdraws_its_open_copy",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_text_or_check_edit_of_the_line_keeps_the_open_copy_and_carries_over",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_an_addition_taken_over_cannot_be_declined_afterwards",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_yes_in_the_same_answer_as_its_jobs_stop_changes_no_line_of_the_stopped_job",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_yes_reopens_a_chosen_time_to_bill_on_the_line",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_the_addition_is_asked_and_counted_open_for_what_it_costs_more",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_an_addition_with_lines_of_its_own_can_still_be_stopped_after_its_take_over",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_a_copy_edited_on_its_addition_to_no_more_than_its_line_is_refused",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_lowered_then_raised_the_change_is_measured_against_what_was_agreed",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_what_an_addition_costs_more_comes_from_the_one_money_calculation",
        "tests/aftersales/test_kan1005_additions.py::test_check_143_noch_offen_is_what_the_yes_changes_with_a_time_to_bill_chosen_on_the_line",
        "frontend/apps/dms/src/modules/aftersales/components/order-detail/Additions.render.test.tsx::shows the changed line on the «Ergänzung» with the line it replaces and what it costs more",
    ),
    # KAN-1005 PR-6: a job accepted before it had a price takes positions without a new answer.
    ("KAN-1005", 150): (
        "tests/aftersales/test_kan1005_additions.py::test_check_150_a_job_accepted_without_a_price_takes_positions_without_a_new_answer",
    ),
    # KAN-1006 PR-1 (Parts' side: the purchase order, the shares, the calls). The order's side —
    # T9, D17, the phone, the advisor told — comes with the bridge (PR-3) and adds its proofs.
    ("KAN-1006", 110): (
        "tests/parts/test_kan1006_purchases.py::test_check_110_the_suppliers_order_number_is_optional_and_a_past_date_is_refused",
    ),
    ("KAN-1006", 111): (
        "tests/parts/test_kan1006_purchases.py::test_check_111_ten_ordered_for_a_line_of_eight_eight_on_the_order_two_on_the_list",
    ),
    ("KAN-1006", 112): (
        "tests/parts/test_kan1006_purchases.py::test_check_112_four_of_ten_arrived_six_still_on_their_way_and_arrived_when_all_are_here",
    ),
    # The order number and no customer; the plate on the purchase is plan step 8 (check 222).
    ("KAN-1006", 115): (
        "tests/parts/test_kan1006_purchases.py::test_check_115_two_lines_ordered_together_at_one_supplier_are_one_purchase_order_with_the_order_number",
    ),
    # The pieces and the money tally over every action of this pull request.
    ("KAN-1006", 131): (
        "tests/parts/test_kan1006_tally.py::test_check_131_every_bought_piece_and_every_rappen_lies_in_exactly_one_place",
        "tests/parts/test_kan1006_tally.py::test_the_comparison_is_live_a_piece_nexotec_drops_stops_the_run",
        "tests/parts/test_kan1006_tally.py::test_check_131_the_ways_off_the_list_are_each_driven_and_counted",
        "tests/parts/test_kan1006_without_order_races.py::test_check_131_two_ways_off_the_list_at_once_never_take_the_same_pieces",
    ),
    # KAN-1006 PR-2, T11: «use for another order» and «write off» («take on stock» is KAN-1007's).
    ("KAN-1006", 130): (
        "tests/parts/test_kan1006_without_order.py::test_check_130_a_part_from_the_list_goes_to_a_line_of_another_order_fully_or_in_part",
        "tests/parts/test_kan1006_without_order.py::test_check_130_a_write_off_needs_its_right_ruling_193",
        "tests/parts/test_kan1006_without_order.py::test_check_130_and_206_a_write_off_is_numbered_with_a_reason_a_name_and_a_time",
    ),
    ("KAN-1006", 152): (
        "tests/parts/test_kan1006_without_order.py::test_checks_152_and_153_the_technician_reads_no_list_and_without_purchase_prices_no_cost",
        "frontend/apps/dms/src/modules/parts/pages/WithoutOrderListPage.render.test.tsx::check 152: the technician, refused the list, sees the refusal and no price",
    ),
    ("KAN-1006", 153): (
        "tests/parts/test_kan1006_without_order.py::test_checks_152_and_153_the_technician_reads_no_list_and_without_purchase_prices_no_cost",
        "tests/parts/test_kan1006_without_order.py::test_check_153_the_cost_block_is_left_out_for_a_reader_without_purchase_prices",
        "frontend/apps/dms/src/modules/parts/pages/WithoutOrderListPage.render.test.tsx::check 153: a reader without «see purchase prices» gets no cost, and the screen shows none",
    ),
    ("KAN-1006", 206): (
        "tests/parts/test_kan1006_without_order.py::test_check_130_and_206_a_write_off_is_numbered_with_a_reason_a_name_and_a_time",
    ),
    # A repeated call acts once, a lower sequence does nothing; «carried out by the daily repair»
    # is the instruction rows' (PR-3).
    ("KAN-1006", 220): (
        "tests/parts/test_kan1006_purchases.py::test_check_220_a_repeated_call_acts_once",
        "tests/parts/test_kan1006_purchases.py::test_check_220_a_late_call_with_a_lower_sequence_does_nothing",
        "tests/parts/test_kan1006_purchase_races.py::test_check_220_the_same_arrival_sent_twice_at_once_acts_once",
    ),
    # Goods received for an order and taken back; from the list written off and taken for an order (PR-2).
    ("KAN-1006", 223): (
        "tests/parts/test_kan1006_purchases.py::test_check_223_every_goods_movement_states_a_fact_for_finance_in_the_same_step_as_the_movement",
        "tests/parts/test_kan1006_without_order.py::test_check_223_a_write_off_states_a_fact_for_finance_with_its_number_and_value",
        "tests/parts/test_kan1006_without_order.py::test_check_130_a_part_from_the_list_goes_to_a_line_of_another_order_fully_or_in_part",
    ),
    # KAN-965 PR-1, the stock row and its journal. 202: the receipts' half (the holds' half is PR-3's).
    ("KAN-965", 202): (
        "tests/parts/test_kan965_stock_races.py::test_check_202_two_receipts_at_the_same_moment_both_count",
        "tests/parts/test_kan965_stock_races.py::test_two_first_receipts_at_the_same_moment_make_one_stock_row",
    ),
    # 203: the rule at the shelf's one writer; the goods receipt dialog that calls it is PR-2's.
    ("KAN-965", 203): (
        "tests/parts/test_kan965_stock.py::test_check_203_a_receipt_on_a_level_below_zero_writes_the_value_difference",
    ),
    # 206: a stock movement is refused by the database; the numbers of receipt and correction are PR-2's.
    ("KAN-965", 206): (
        "tests/parts/test_kan965_stock.py::test_check_206_a_stock_movement_cannot_be_changed_or_deleted_in_the_database",
    ),
}

# (ticket, check) -> why this ticket has nothing to prove for a check of `EVERY_SCREEN`.
NOT_THIS_TICKET: dict[tuple[str, int], str] = {}

# Tickets whose work is merged: every check they own is proven (or excused above).
BUILT: frozenset[str] = frozenset({"KAN-963"})  # merged 2026-12-07 (KAN-1078)

# KAN-1010 (criterion 6): check -> the recorded test drives (frontend/apps/dms/e2e-drives/, ADR-367)
# that show it on the screen on staging, as `path::title` of the drive's test. A drive proves what a
# person sees, often only a part of a check: the comment says which part. It adds to a check's proofs
# above and never stands in for them (ADR-011: no test is deleted because a drive covers the same
# ground), so a check named here has a proof in `PROOFS` too. Slice 1's checks a slice-2 drive shows
# (53, taking «Rechnungsbereit» back) are named in slice 1's index.
DRIVE = "frontend/apps/dms/e2e-drives/drives/"
ARTICLE_TAKE_BACK = DRIVE + "slice2-article-take-back.drive.ts::Ein Artikel am Auftrag, und «Rechnungsbereit» zurückgenommen"
CUSTOMER_ANSWERS = DRIVE + "slice1-customer-answers.drive.ts::Der Kunde antwortet: ja, nein und eine Ergänzung"

DRIVES: dict[int, tuple[str, ...]] = {
    # A new article line proposes the article's list price and says so («Vorschlag: Listenpreis»; not:
    # the price by hand first, purchase price with markup, or no price at all).
    103: (ARTICLE_TAKE_BACK,),
    # The list price of a Betrieb that keeps prices net is proposed net (not: a Betrieb keeping them
    # gross).
    105: (ARTICLE_TAKE_BACK,),
    # The technician's phone lists the job's part with its name, our number and the quantity in its
    # unit (not: its state and place, which come with KAN-1006 and KAN-965).
    124: (ARTICLE_TAKE_BACK,),
    # The package made at «Rechnungsbereit» holds the article line with its amount (not: that the
    # order's and the package's totals are the same).
    135: (ARTICLE_TAKE_BACK,),
    # A line added to an accepted job opens «Ergänzung 1», which waits for its own answer while the job
    # keeps its yes: with labour (slice 1's drive of the customer's answers, which showed check 5 as
    # this check replaced it) and with an article line (not: a higher price, paying less, or a package).
    136: (CUSTOMER_ANSWERS, ARTICLE_TAKE_BACK),
    # No «CHF» on the technician's phone where it lists the job's parts (not: that he cannot read the
    # order or its article search).
    152: (ARTICLE_TAKE_BACK,),
}
