---
name: build-tailwindplus-page
description: Build a page or screen from TailwindPlus components, such as a landing page, dashboard, settings screen or checkout, including from a sketch or description.
---

# Build a page from TailwindPlus components

Use one framework, Tailwind CSS version and mode for the whole page: what the user asked for, then
the project settings in the server's instructions, then what the project already uses. The mode
`system` has both themes, and `light` and `dark` have one. Ecommerce components have only a light
theme, so write their dark styles by hand if the project needs them, and tell the user.

## Start from a complete page

Each product has complete pages. List them with `list_component_names`, by these prefixes:

- `Marketing.Page Examples`: landing, pricing and about pages
- `Application UI.Page Examples`: home, detail and settings screens
- `Ecommerce.Page Examples`: storefront, category, product, cart, checkout and order pages
- `Application UI.Application Shells`: layouts for other application screens

If one is close, adapt it, because its sections already fit together. Otherwise, search for each
section by kind, such as `pricing` or `stacked list`, and choose from the text in the results.
Retrieve code only for the components chosen. Previews are long, so get one only if the client
displays it.

## Fit it to the project

- Keep one header, one `main`, one footer and one `h1`, because many components bring their own.
- Make repeated `id` values and variable names unique, and combine the imports.
- Replace the accent color with the project's, including hover and focus styles.
- Remove sample testimonials, logos and statistics, or mark them as placeholders. Tell the user
  which sample prices and text are left.
- Follow comments in the code that ask for configuration, and ask before adding a package.
- Mark each component's code with Start and End comments, as the server's instructions describe.
  Mark code adapted from a complete page as one, with the page's name.

Tell the user which components were used, by full name, and what was not checked.
