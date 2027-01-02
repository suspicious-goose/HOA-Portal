# Security review: release 0.246.0 (`main...claude/project-thread-1wyctg`)

The helper answers by text in plain words when only a part of the documents names another home, and leaves that part out. No migration, dependency, workflow, outbound host or anonymous page.

Fresh read-only reviewers read the change on 2027-01-02 (UTC): bugs, claims and exposure as one delta review, after three rounds on its parts, and one more on the fixes. It was not a full read of the whole code. **Counts:** critical 0, high 1 (in a fix, before release), medium 9, low 6. The claims on scoping, the register, what goes to the AI, and the assistant's limits were checked on the changed paths and held; the change touches nothing the other claims are about. bandit: nothing in the changed modules.

## Fixed

- **A long list of lots could hang the reply** (high, in a fix): the pattern that reads such a list took twice as long for each lot. It now reads 300 lots at once, tested.
- **A rule for certain homes told as the general one:** a section that leans on another ("On those lots", "Their owners", "the lots in Section 4.1", "Road Lots") is read with the section that names the homes; a short heading that names them is kept; an item that speaks of the one beside it isn't left out alone.
- **The person's own home among the others:** found in lists, ranges, words and headings, so they get the link and not the general rule.
- **A cut answer says so:** it ends in "...", so a condition at its end is never dropped unseen. Their own records say where the rest is.
- **A reply that rests only on the board's own typed answer** no longer fails.
- **Ordinary rules stay:** contents lines, section numbers and "these restrictions" are no longer taken for homes.

## Accepted

- A second look at a question is a second AI call. It counts toward the month's limit, not toward the person's own.
- A document can name certain homes in words that no list foresees. The reply then still says where it comes from, and no other home's own record is ever in it.
