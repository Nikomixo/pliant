# Rubric

Each criterion is scored on a scale of 0 to 4. The table gives the descriptions for 0, 2 and 4; a 1 or a 3 falls between the two descriptions on either side of it.

| Criterion | What it measures | 0 | 2 | 4 |
|---|---|---|---|---|
| Rule Expression | How faithfully the tool can represent a rule the way the user states it. | The rule can't be entered at all. | Only a rough approximation, or with hard coded handmade events. | Entered as stated, works with unique cases (such as every other week). |
| Language Input | How naturally the user can give the tool their rules and changes, and whether the tool can properly interpret what they mean (e.g. 'after work', or 'the day before my appointment'). | Forms and settings only, rules have to be manually typed field by field. | Free-form text, but sentences are often misinterpreted. | Free-form text and voice with 90% accuracy on the first try. |
| Hard rule adherence | Correctly schedules hard rules (e.g. work shifts, appointments, etc.). | Violations in >10% of test schedules. | 1-10% violations in test schedules. Occasionally warns if any hard rules overlap. | No violations in test schedules. Correctly warns if any hard rules overlap. |
| Soft rule adherence | Optimizes soft rules in a schedule (e.g. exercise, sleep, weekly tasks). | Completely ignores soft rules. | Soft rules met, but scheduling might be not optimal (e.g. uneven spacing, out of range, not properly adjusted for hard rules). | Soft rules met, scheduling is optimized around hard rules. |
| Adapting to change | Correctly rebuilds schedule upon any sudden changes while adhering to rules. | Schedule breaks or must be rebuilt by hand. | Valid schedule, but may need manual fixes or ignores some soft rules. | Valid and is correctly rebalanced against all rules automatically. |
| Clarifying questions | Asks questions to fill missing data required to optimize schedule (e.g. commute times). | Never asks, or invents answers. | Asks, but either too often or when questions don't matter. | Asks only when the answer would change the schedule, and uses that information during scheduling. |
| Explanation | Properly states what changed and what rules caused the change. | No explanations. | Shows what changed. | Says what moved, and which rule caused it. |
| Temporary overrides | Allows users to bend rules for a limited time. | Not possible. | Made possible by editing rules one at a time, or is possible but doesn't properly restore the rules afterwards. | Users can pause the rules and restore them after a set period of time. |
| Effort to use | How much work it takes to enter a standard test week. | Takes over 30 minutes, or schedule has to be rebuilt by hand. | Takes 10 to 30 minutes, with unnecessary steps or screens. | Takes under 10 minutes, mostly in one smooth conversation. |
| Control and recovery | Can the user review, undo, and fix mistakes. | Changes are applied with no way to undo. | Mistakes can be fixed by manually editing events afterwards. | Mistakes can be fixed in plain language, changes can be easily undone in natural language. |
