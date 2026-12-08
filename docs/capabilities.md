# What Pliant can do today

As of milestone 11 (HTTP API). Updating this file is part of finishing every milestone (CLAUDE.md, "Working agreements").

**Status** is one of:
- **built**: working, and covered by the tests named in the row
- **partly built**: some of it works and is tested; the row says what is missing
- **planned**: not built; no test covers it

A capability is only marked built if a test covers it. Tests are named as `file::test`, in `backend/tests/`.

**Rubric:** the course rubric is not in the repo yet (CLAUDE.md expects it in `docs/`). The rubric column is left as "—" until it is added, so rows are not matched to rubric criteria by guesswork.

The solver and storage can be used from Python or through the local HTTP API. There is no chat or app yet, so the example sentences are what the user will say once the chat layer exists. Today the same rules are written as Python objects or JSON (see "How to try it").

## Scheduling

| Capability | Status | Example sentence | Tests | Milestone | Rubric |
|---|---|---|---|---|---|
| Overnight events are one event, not two | built | "My shift is 7 PM to 7:30 AM." | `test_schema::test_overnight_shift_is_one_event_of_twelve_and_a_half_hours`, `test_recurrence::test_saturday_shift_is_one_event_ending_sunday_morning` | 1 | — |
| Weekly recurrence, and every other week from an anchor date | built | "I work Wed, Thu, Fri, and every other Saturday starting this Saturday." | `test_recurrence::test_anchor_week_has_four_shifts`, `test_recurrence::test_saturday_shift_returns_two_weeks_later`, `test_scenario1::test_off_week_schedules_three_shifts` | 1 | — |
| Hard rules are never broken; clashing hard rules are reported by name | built | "I have a dentist appointment Wednesday at 8 PM." (during a shift) | `test_scenario1::test_overlapping_hard_rules_are_reported_not_broken`, `test_scenario7::test_no_hard_rule_is_broken` | 1 | — |
| Commute blocks before and after each shift | built | "My commute is 30 minutes." | `test_recurrence::test_commute_blocks_surround_each_shift`, `test_scenario2::test_commute_blocks_sit_right_before_and_after_each_shift` | 2 | — |
| Exercise: a number of sessions a week, spaced evenly, never during work, commute or sleep | built | "At least four one-hour workouts a week, spread out." | `test_scenario2::test_empty_week_spaces_four_sessions_exactly_42_hours_apart`, `test_scenario2::test_sessions_never_overlap_work_commute_or_sleep` | 2 | — |
| The same rules always give the same schedule | built | — | `test_scenario2::test_same_input_gives_same_schedule`, `test_scenario4::test_same_input_gives_the_same_result` | 2 | — |
| Sleep: a hard minimum and a soft target | built | "At least 6 hours of sleep, ideally 8." | `test_scenario3::test_seven_sleeps_of_eight_hours_when_there_is_room`, `test_scenario3::test_squeezed_week_sleeps_less_but_at_least_the_minimum` | 3 | — |
| Keep the work-day sleep rhythm on days off unless forced | built | "Don't flip my sleep on days off unless you have to." | `test_scenario3::test_days_off_keep_the_work_day_rhythm`, `test_scenario3::test_flip_only_when_necessary` | 3 | — |
| Goal priority: importance first, then the fixed category order; `must` makes a goal hard | built | "Exercise matters more to me than a steady bedtime." | `test_priority::test_importance_beats_category_order`, `test_priority::test_default_order_is_sleep_length_rhythm_exercise`, `test_scenario3::test_must_on_sleep_length_makes_the_target_hard` | 3 | — |
| Nothing dropped silently: every unmet goal is reported with a reason | built | — | `test_scenario3::test_no_room_for_the_minimum_is_reported_with_a_reason`, `test_scenario3::test_rhythm_without_a_sleep_rule_is_reported_not_dropped` | 3, 7 | — |
| A new event re-balances the week, moving as little as possible | built | "I have a doctor's appointment next Tuesday at 10 AM." | `test_scenario4::test_only_tuesdays_sleep_moves`, `test_scenario4::test_only_what_the_appointment_forces_changes`, `test_scenario4::test_a_tiny_improvement_is_not_worth_a_move` | 4 | — |
| Every change is explained, naming the rule that caused it | built | — | `test_scenario4::test_tuesdays_sleep_change_names_the_doctor`, `test_changes::test_moved_event_names_what_now_occupies_its_old_slot`, `test_changes::test_causes_chain_through_moved_events` | 4 | — |
| A one-day change to a shift; a late start moves the start only | built | "I'm starting work two hours late today." | `test_scenario5::test_wednesday_shift_starts_two_hours_late_and_ends_as_usual`, `test_scenario5::test_only_the_commute_before_the_shift_moves`, `test_scenario5::test_everything_after_the_shift_is_identical` | 5 | — |
| Re-planning mid-week keeps the past as it was | partly built: sleeps, sessions and ended weeks stay put; fixed events earlier in the current week still follow the current rules (gap 11) | "I'm starting work two hours late today." (said at noon) | `test_scenario5::test_late_start_at_six_pm_changes_nothing_before_six_pm`, `test_scenario5::test_an_event_in_progress_is_neither_moved_nor_cut`, `test_planner::test_an_ended_week_is_not_replanned` | 5, 10 | — |
| Pause rules for a date range, and restore them after | built | "Next week I'm out of town." | `test_scenario6::test_no_work_commute_or_exercise_while_away`, `test_scenario6::test_rules_return_outside_the_pause`, `test_scenario6::test_a_pause_across_two_weeks_is_split_between_them` | 6 | — |
| Essential rules are only paused after confirmation; sleep is never paused | built | "Pause my medication while I'm away." | `test_scenario6::test_a_protected_rule_needs_the_users_confirmation`, `test_scenario6::test_sleep_and_rhythm_cannot_be_paused` | 6 | — |
| An impossible request gives the best schedule that fits, a warning, and the rules taking the time | built | "Eight workouts a week." (more than the free time allows) | `test_scenario7::test_too_much_exercise_still_gives_a_schedule`, `test_scenario7::test_the_report_names_the_rules_taking_the_time` | 7 | — |
| Consecutive weeks join up (no overlaps or jumps at Sunday midnight) | built | — | `test_week_boundary::test_base_weeks_solved_in_order_join_up`, `test_week_boundary::test_scenario7_weeks_solved_in_order_join_up`, `test_boundary::test_overlapping_events_across_the_boundary_are_caught` | 8 | — |
| Buffers the user asks for between events | built | "I want 30 minutes after getting home before I exercise." | `test_buffer_schedules::test_exercise_waits_after_getting_home_from_work`, `test_buffer_schedules::test_a_wind_down_gives_way_to_sleep_length_by_default`, `test_buffer_schedules::test_two_fixed_events_too_close_are_reported_and_the_week_still_solves` | 9 | — |
| Missing information is asked for once, then stored as a fact | partly built: the missing fact is reported and, once given, stored and used; until then the commute counts as 0 minutes (gap 2), and nothing asks the user yet (chat layer) | "My commute is 30 minutes." | `test_scenario2::test_missing_commute_is_reported_and_assumed_zero`, `test_planner::test_a_fact_is_asked_once_then_stored` | 2, 10 | — |
| Conflicting goals: ask which wins and remember the answer | partly built: conflicts are reported with every goal involved; nothing asks or stores the answer (gap 4) | "Sleep matters more than the fourth workout." | `test_scenario3::test_goals_that_only_fail_together_are_all_reported`, `test_scenario7::test_sleep_and_exercise_that_only_fail_together_keep_the_sleep_minimum` | 3, 7 | — |
| Relative timing that moves with its event | planned (gap 3), no milestone yet | "Exercise after work." | — | — | — |
| Flip to night sleep on days off, if the user wants it | planned (gap 5), no milestone yet | "On days off I want to sleep at night." | — | — | — |
| Temporary changes to any rule for a date range | planned; pauses are the built special case | "Sleep 10 hours a night this week." | — | 12 | — |

## Storage

| Capability | Status | Example sentence | Tests | Milestone | Rubric |
|---|---|---|---|---|---|
| Every rule is checked against the schema before it is stored | built | — | `test_schema::test_parses_from_json_like_llm_output`, `test_schema::test_rule_union_rejects_unknown_kind`, `test_planner::test_an_invalid_rule_set_raises_and_saves_nothing` | 1, 10 | — |
| Rules, facts and every version of each week are stored, with history | built | "What did my week look like before the doctor?" | `test_storage::test_rules_as_of_each_revision`, `test_storage::test_schedule_versions_count_up_per_week`, `test_storage::test_a_solved_week_reads_back_equal` | 10 | — |
| A change re-plans every planned week that has not ended | built | "I have a doctor's appointment next Tuesday at 10 AM." | `test_planner::test_doctor_moves_only_tuesdays_sleep_and_flows_into_next_week`, `test_planner::test_weeks_with_a_gap_are_replanned_on_their_own` | 10 | — |
| A change that breaks a hard rule saves nothing and names the clash | built | "Dentist Wednesday at 8 PM." (during a shift) | `test_planner::test_a_clash_is_refused_with_its_rules_and_dates`, `test_planner::test_a_clash_in_a_later_week_refuses_the_whole_change`, `test_storage::test_a_failed_transaction_saves_nothing` | 10 | — |
| Undo a change | planned: a new revision restoring earlier rules | "Undo that." | — | — | — |

## Interfaces

| Capability | Status | Example sentence | Tests | Milestone | Rubric |
|---|---|---|---|---|---|
| HTTP API: read rules, facts, revisions and weeks with their history; change rules and facts; plan weeks | built (local only, no authentication) | — | `test_api::test_apply_saves_a_revision_and_new_versions`, `test_api::test_rules_and_facts_now_and_as_of_a_revision`, `test_api::test_shortcuts_each_make_one_revision_and_replan` | 11 | — |
| Preview a change before saving it, and save only what was previewed | built | "What would happen if I add a doctor's appointment Tuesday?" | `test_api::test_preview_saves_nothing_and_matches_what_apply_saves`, `test_api::test_apply_with_the_fingerprint_of_another_change_is_refused`, `test_planner::test_prepare_saves_nothing_and_commit_saves_what_was_prepared` | 11 | — |
| Two changes made at once never undo each other | built | — | `test_api::test_a_second_change_on_the_same_base_is_stale`, `test_planner::test_a_change_prepared_before_another_was_saved_is_stale` | 11 | — |
| Every error has a code the chat layer can act on (for example, offer to resolve a clash) | built | — | `test_api::test_every_error_code`, `test_api::test_a_hard_clash_names_the_rules_and_dates` | 11 | — |
| Plain-language input: the LLM turns what the user says into rules | planned | any of the above | — | after 12 | — |
| Authentication, so the API can be used beyond this machine | planned | — | — | before any exposure | — |
| Clarifying questions, only when the answer changes the schedule | planned | "Does your shift still end at 7:30?" | — | after 12 | — |
| Mobile app (PWA) | planned | — | — | later | — |
| Google Calendar sync | planned; needs daylight saving time first (gap 1) | — | — | later | — |
| Voice input | planned | — | — | later | — |

## Can't do yet

The full list, with reasons, is in [known-gaps.md](known-gaps.md). The most important ones:
- Daylight saving time is not handled, so overnight durations are off by an hour twice a year (gap 1).
- A missing commute is scheduled as 0 minutes until it is given (gap 2).
- No relative timing ("after work"), no asking which goal wins, and no night sleep on days off (gaps 3 to 5).
- No chat or app yet: rules are written as Python objects or sent to the API as JSON.
- The API has no authentication, so it only listens on this machine.

## How to try it

From the repo root, with the virtual environment set up:

```
.venv\Scripts\python demo\demo_all_scenarios.py    # every reference scenario, two weeks each
.venv\Scripts\python demo\demo_my_schedule.py      # a sample personal schedule over three weeks
.venv\Scripts\python -m pytest                     # the whole test suite
```

The demos print each solved week, the changes and their causes, and any join problems between weeks. See [demo/](../demo/).

To try the API, start it from the `backend` folder with `..\.venv\Scripts\python -m app.main` and open `http://127.0.0.1:8000/docs`. See the [README](../README.md).
