# Migration guide: premium components in WeasyPrint PDFs

This guide maps the syntax patterns of the premium reference document
(`premium-reference.pdf`) to the syntax that renderknecht's WeasyPrint
backend supports. Use it to move a document from the reference tool's
authoring system to renderknecht.

How to read this guide:

- "Before" is the reference tool's syntax. "After" is the renderknecht
  syntax that renders the same component. The "after" examples are real
  renderknecht syntax; the [premium component
  example](premium-components.md) renders every one of them.
- Components marked *shared* also render with the LaTeX backend and in the
  standalone HTML export, because they are ordinary Pandoc Markdown.
- Components marked *print only* need the WeasyPrint backend. The LaTeX PDF
  and the HTML export show the content in plain form, without the layout.
- The [rendering reference](rendering-reference.md) covers the shared
  elements (headings, lists, tables, blockquotes, code, endnotes, task
  lists, figures, footnotes). This guide covers the premium layout
  components.

## Callouts

The reference tool uses the Obsidian callout notation:

```markdown
> [!tip] Titel
> Inhalt des Callouts.
```

renderknecht uses a named Pandoc fenced div. The title is the first bold
line of the body:

```markdown
::: tip
**Titel**

Inhalt des Callouts.
:::
```

The callout types map one to one: `note`, `tip`, `warning`, `danger`, and
`error`. Multi-paragraph callouts, lists, and code work inside the div,
because the body is ordinary Markdown. Keep a blank line after the title
line.

Obsidian callout syntax renders as a plain blockquote in renderknecht. It
does not raise an error, but the bar and the fill are missing.

## Lead, pull quote, highlight, fine print, caption

The reference tool uses the same `:::` fences; renderknecht supports the
same names with the same meaning:

| Reference syntax | renderknecht syntax | Behavior |
| --- | --- | --- |
| `::: lead` | `::: lead` | Shared (styled in print, plain paragraph elsewhere) |
| `::: pullquote` | `::: pullquote` | Print only |
| `::: highlight` | `::: highlight` | Print only |
| `::: highlight-accent` | `::: highlight-accent` | Print only |
| `::: caption` | `::: caption` | Print only |
| `::: fineprint` | `::: fineprint` | Print only |

No change is needed for these blocks. The captions of figures and tables
keep working through Pandoc's own syntax (`![caption](image)` and the
`Table:` line); use `::: caption` when you want a standalone caption with
the coral top rule under an element that is not a figure or table.

## KPI grid and formula strip

Both blocks read a bullet list with `value | label` items:

```markdown
::: kpi-grid
- 8.000 € | Investition Phase 1
- 6 Wochen | Umsetzungsdauer
:::
```

```markdown
::: formula
- 2.350 | Belegungstage je Prozentpunkt
- ×
- offen | Deckungsbeitrag je Belegungstag
- =
- 47 | Jahreseffekt
:::
```

An item without a pipe is an operator (`×`, `÷`, `+`, `−`, `=`; `*` and
`-` work too). The term after `=` prints as the result with the coral
underline. A term with the value `offen` prints as a dashed placeholder.
Put a blank line before and after every item line, so the list parses as
one list.

## Columns

The reference tool separates columns with a line that carries `///`:

```markdown
::: columns
**Linke Spalte**
Inhalt links
///
**Rechte Spalte**
Inhalt rechts
:::
```

renderknecht supports the same fence, but the separator must stand alone
as a paragraph: keep a blank line before and after the `///` line. A
separator that glues to the next line makes pandoc parse the columns as
one flow, so the columns stack and the separator prints as literal `///`.
A thematic break (`---`) means the same thing:

```markdown
::: columns
**Linke Spalte**

Inhalt links

///

**Rechte Spalte**

Inhalt rechts
:::
```

The `columns-outer` variant works the same way and right-aligns the last
column; the `///` separator also needs its blank lines there. Write address
lines as a line block (one `|` per line), so each address line keeps its
own row:

```markdown
::: columns-outer
**Auftraggeber**

| Kunde GmbH
| Musterstraße 1
| 1010 Wien
///
**Auftragnehmer**

| Consulting GmbH
| Beispielpromenade 7
| 20354 Hamburg
:::
```

## Sidebar and cover-bottom

The fences carry the same names and meaning:

```markdown
::: sidebar
**Titel der Randbox**

Inhalt der Randbox.
:::
```

The profile blocks of the reference tool (`::: kandidat` and
`::: kandidat-team`) have no renderknecht equivalent; a document that
carries one shows its content as ordinary Markdown, without the card
layout.

The cover-bottom block anchors its content at the foot of the page and
breaks to a new page afterwards. The break does not belong to the block
itself: the anchored block sits out of the page flow, so the renderer
emits a page-break companion in the normal flow right after it. The break
fires even when the running text reaches close above the block. The block
reserves no space, so put it on a page with room at the foot, typically
the cover:

```markdown
::: cover-bottom
::: columns
**Für**

| Kunde GmbH
| zH Frau Maxima Muster
///
**Erstellt von**

| Consulting GmbH
| Beispielpromenade 7
| 20354 Hamburg
:::

::: fineprint
Vertraulichkeitsvereinbarung.
:::
:::
```

Nested fenced divs need the inner fences closed before the outer one;
renderknecht does not swallow an extra `<!-- pagebreak -->` after the
block, so omit it (the generated companion breaks the page itself).
Write the address lines as a line block (one `|` per line), so each line
keeps its own row.

## Title page

The reference tool builds its cover from the document metadata and a
fixed layout. renderknecht offers the same cover as an opt-in block:

```markdown
---
title: Der Titel
subtitle: Der Untertitel
author:
  - Die Autorin
date: 13.12.2026
---

::: title-page
:::
```

The block carries no content of its own. It switches the WeasyPrint
render to a dedicated title page that shows the title, subtitle, author
lines, and date from the front matter: a thin coral rule near the top,
the title group about one third down the page, and the company logo and
date lower on the same axis. The table of contents or the body starts on
the next page. The cover prints no footer: no running title, no page
number, no footer rule.

The company logo on the cover and in the footer center is a deployment
asset, not document content: put an SVG file at
`$XDG_CONFIG_HOME/renderknecht/footer-logo.svg` (or drop it into the
mounted resources directory of a container deployment). The file must be
a self-contained SVG, so the artwork stays vector in the PDF. Without
the file, the cover shows only the date and the footer center stays
empty. A pad on the web route cannot choose a logo; the same approved
file serves every render of that deployment.

Documents without the block keep the opening title block at the top of
the first page. `cover-bottom` stays available for content anchored at
the foot of a page.

## Signature blocks

The reference tool marks a signature table with an HTML comment:

```markdown
<!-- signature -->
| | |
|---|---|
| Robert Kautzky | Anna Muster |
```

renderknecht uses a `signature` fenced div around the table. One column is
one party and one row is one data line. A column that pandoc creates as an
empty artifact is not a party: a one-party table writes one separator
segment (`|---|`), a two-party table two (`|---|---|`). The renderer
generates the two fields of the reference layouts for every party: a
narrow "Datum, Ort" field and a wider "Unterschrift" field, side by side
and left-weighted. The data lines (name, role, company, prefill text)
print below the signature field, one line per row, like the reference
shows them. Leave the label rows and the empty gap rows out; the table
carries only the data lines:

```markdown
::: signature
| Robert Kautzky | Dr. Anna Muster |
|---|---|
| Geschäftsführer | Vorstand |
| Consulting GmbH | Kunde AG |
:::
```

A one-column table is the single-party layout of an offer; write its
separator with one segment:

```markdown
::: signature
| Dr. Anna Muster |
|---|
| Vorstand |
| Kunde AG |
:::
```

A two-column table gives both parties the same pair of fields.

## Page breaks and landscape sections

The reference tool uses HTML comment markers:

```markdown
<!-- pagebreak -->
<!-- landscape -->
<!-- landscape-start -->
<!-- landscape-end -->
```

renderknecht's WeasyPrint backend supports the same markers in CLI
renders. A pad on the web route cannot use them, because raw HTML never
passes that route (see below).

```markdown
Text before the break.

<!-- pagebreak -->

Text on a new page.
```

The single `<!-- landscape -->` marker puts the next block (typically a
table) on landscape pages. The `landscape-start` / `landscape-end` pair
wraps a whole section, headings included. After either form, the portrait
layout resumes on the page after the landscape content: a landscape
section forces the following content onto a new page, because WeasyPrint
would otherwise keep printing on the named landscape page. An
`orientation: landscape` front-matter key for the whole document is not
supported; wrap the sections that need it instead.

Adjacent `<!-- pagebreak -->` markers do not create blank pages: an empty
break collapses into the next one.

## Branded Mermaid diagrams

Set the front-matter key `mermaid-brand: true` to render the Mermaid
diagrams of a document in the print palette (ink, coral, pale tint) with
Raleway labels. The key belongs to the WeasyPrint print path; the LaTeX
backend and the HTML export ignore it and keep their own diagram looks.
Diagram subprocesses stay a CLI feature: the web route renders no
diagrams, so branded Mermaid does not apply there either.

## Web behavior (HedgeDoc route)

The web render uses the same components, with three differences:

- Raw HTML never passes the route. The comment markers (`<!-- pagebreak
  -->`, `<!-- landscape -->`, `<!-- signature -->`) print as visible text
  in a pad's PDF. Use the fenced div forms on the web route.
- The filter drops the attributes of divs and spans in web renders, so a
  pad cannot carry event handlers or styles into the PDF. Component
  classes and syntax-highlighting classes survive.
- No diagram subprocesses run. Mermaid blocks become a visible note in
  the PDF.

## Quick reference

| Reference tool pattern | renderknecht pattern | Route |
| --- | --- | --- |
| `> [!tip] T` + `> body` | `::: tip` + `**T**` + body + `:::` | CLI + web |
| `::: lead` | `::: lead` | CLI + web |
| `::: kpi-grid` with `- W \| L` | same | CLI + web |
| `::: formula` with terms/operators | same | CLI + web |
| `::: columns` with `///` line | `::: columns` with blank lines around `///` | CLI + web |
| `::: columns-outer` | same, address lines as line blocks | CLI + web |
| `::: sidebar` | `::: sidebar` | CLI + web |
| `::: kandidat` / `::: kandidat-team` | removed; the content prints as plain Markdown | - |
| `::: cover-bottom` | `::: cover-bottom`, no extra pagebreak | CLI + web |
| cover from metadata | `::: title-page`, logo as `footer-logo.svg` asset | CLI only |
| `<!-- signature -->` + table without gap rows | `::: signature` + data lines only, one separator segment per party | CLI + web |
| `<!-- pagebreak -->` | `<!-- pagebreak -->` | CLI only |
| `<!-- landscape -->` | `<!-- landscape -->` before the block | CLI only |
| `<!-- landscape-start/end -->` | same pair | CLI only |
| `orientation: landscape` | wrap sections in landscape markers | CLI only |
