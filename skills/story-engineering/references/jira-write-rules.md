# Jira write rules

How `story-engineering` writes to Jira in Step 6. Follow these exactly.

## Confirmation gate

Never call a Jira write tool without the analyst's explicit "yes" for that ticket. Show exactly what will be
written (the full description, and any summary / label / link changes) and ask:

> *"Update `<KEY>` with this description? The current description will be kept at the end under
> 'Original description'."* — or, for a new ticket: *"Create this as a `<issue type>` in `<project>`?"*

Declined or no answer → write nothing. Confirm each ticket separately when there are several.

## Updating an existing ticket (refinement mode)

1. Fetch the ticket again with `getJiraIssue` right before writing, and compare its description with the one
   read in Step 1. If it changed in between, show the difference and ask before continuing.
2. New description = the refined description (ticket template) + a blank line + a section
   `## Original description` holding the previous description **verbatim**. Never drop, reword or tidy the
   original; Jira's history also keeps it, but readers should not have to dig for it.
3. Write it with `editJiraIssue` (field `description`). Change `summary`, labels or links only when the analyst
   approved those specific changes. Never change status, assignee, sprint or any other field.
4. When the team prefers comments, post the refined version with the comment tool instead and leave the
   description alone.

## Creating a ticket (drafting mode)

- Ask for the Jira project and issue type (Story, Task, Bug, …) unless the analyst named them; never guess.
- Create with `createJiraIssue` (summary + description from the template). Link it to the epic or related
  tickets the analyst named, using the link types they choose.
- For several tickets from one requirement, create them one at a time, each confirmed, and add the links
  between them after all exist.

## Format

Write Markdown; the Atlassian MCP converts it for Jira. If a write fails on formatting, retry once with the
template's headings as plain bold lines, and report the failure verbatim if it fails again.

## After writing

Reply with the ticket URL(s) and a one-line summary of what changed. Remind the analyst that the update
starts Scope Analysis (where configured) and that `/breeze:generate-code <KEY>` is the developer's next step.
