# Security review: release 0.245.0 (`main...claude/project-thread-1wyctg`)

Answers by text hold the information itself, a text never answers about another home, the board reads the replies, and a test system's test phone gets ordinary texts. Two migrations (comms 0081, community 0068). No dependency, workflow, outbound host or anonymous page.

Three fresh read-only reviewers (bugs, claims, exposure) read the release on 2027-01-02 (UTC), after seven rounds on its parts. **Counts:** critical 0, high 0, medium 1, low 6, info 3. The release's own code was read in full. The claims it doesn't touch were checked lightly: their code is unchanged since 0.244.0, and no breach was seen. Nothing ran against a live site. bandit and pip-audit ran clean.

## Fixed

- **Another home with the same number** (medium): "home 5" or "lot 12" before another street's name was read as the texter's own home, so a title or passage about it could go out.
- **Other ways to name a home:** half of a double surname, "L7", "Exempt: 212", a second lot after a semicolon, and "the ... Lane property".
- **Only what every owner may read:** a board member or manager without a home got the board's settings and staff guides searched for a text.
- **Within one home:** their requests stay off a phone that two people of the home confirmed, and a tenant's phone gets nothing of the owner's.
- **Open votes:** the order in a text no longer hints at whether the person voted, and an amendment ballot is no longer left out.
- The manual said that the Testers page asks for a fresh check; it doesn't.

## Accepted

- Changing the phone on a tester's line asks for no fresh check and doesn't tell the board: it exists on test systems only, and sign-in codes don't go to it.
