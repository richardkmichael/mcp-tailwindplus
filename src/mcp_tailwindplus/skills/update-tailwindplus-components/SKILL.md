---
name: update-tailwindplus-components
description: Update TailwindPlus components already in a project to their current versions, or to another theme mode or Tailwind CSS version, and keep the project's own changes. Also use to list which TailwindPlus components a project uses, and which are out of date.
---

# Update TailwindPlus components

The server has only the current version of each component. To tell the project's changes from
TailwindPlus's, find the code as it was first added in version control.

## Find the components

1. Look for pairs of comments that name a component and its version. If the version matches the one
   `list_tailwindplus_information` returns, the component is up to date:

   ```
   // Start: Application UI.Forms.Input Groups.Input with leading icon | v.2025-07-15-002529
   // End: Application UI.Forms.Input Groups.Input with leading icon | v.2025-07-15-002529
   ```

   Older comments can have `>` in the name instead of dots. Tools take the name with dots.

2. Pass every other file whole to `find_components_in_code`. It can miss a heavily edited component,
   or return one that is not there.

3. When a match has low coverage, pass only that part of the file to `search_components_by_code`.
   Changing only the colors lowers a correct match to about 0.55, and scores near 0.1 mean no match.
   Related components can score almost the same, so compare their code.

If the request is only to list components, report them and stop.

## Update them

Unless the user already said to go ahead, show the matches and ask which to update.

Get the current code with the match's Tailwind CSS version and mode, unless the user wants others.
Then compare:

- Original with current: TailwindPlus's changes, to apply.
- Original with project: the project's changes, to keep.

Edit the project's file rather than replacing it. Without an original, treat text, data, props,
handlers and brand colors as the project's, and ask about anything unclear.

Update the version in both comments of a pair, and add pairs where they are missing. Ask before
adding a package, and before moving a project from Tailwind CSS 3 to 4.

Report what was updated, what was kept, and what was uncertain or not checked.
