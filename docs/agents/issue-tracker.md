# Issue tracker: GitHub

Use `gh` with `rajesh-ms/g_style-investment-agent`. Confirm `origin` matches
before writing. Issues are public. Publish only when authorized and use synthetic
examples. The checked-in design and plan govern M01. Roadmap IDs are not issues.

**PRs as a request surface: no.**

- List: `gh issue list --state open --json number,title,labels,assignees`.
- Read a ticket and discussion: `gh issue view <number> --comments`.
- Publish a ticket: `gh issue create --title "<title>" --body-file <reviewed-file>`.
- Comment: `gh issue comment <number> --body-file <reviewed-file>`.
- Change a role: `gh issue edit <number> --remove-label "<old>" --add-label "<new>"`.
- Resolve: `gh issue close <number> --comment "<verification evidence>"`.

Use GitHub's native blocking links for dependencies. If unavailable, place
`Blocked by: #<number>` at the start of the dependent issue. Work on an
unassigned ticket only after all blockers close. Link the design and
acceptance checks instead of copying a second version of the plan.
