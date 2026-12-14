-- Premium print components for the WeasyPrint PDF backend.
--
-- The filter turns named Pandoc fenced divs into the HTML structure that the
-- premium rules of print.css position, and it maps the comment markers of
-- CLI renders (page breaks, landscape sections) to divs. It runs on every
-- WeasyPrint render, CLI and web. The LaTeX PDF path and the HTML export do
-- not load this filter, so their output stays unchanged.
--
-- Data format of the components (each is one fenced div):
--
--   ::: columns            two or more text columns, separated by a line
--     left text            with `///` or a thematic break (`---`)
--   ///
--     right text
--   :::
--
--   ::: kpi-grid           bullet list, one tile per item `- value | label`
--   - 8.000 € | Investition
--   :::
--
--   ::: formula            bullet list of terms and operators; an item with
--   - 2.350 | Tage         a pipe is a term, an item without one (×, =, ...)
--   - ×                    is an operator; the term after `=` is the result;
--   - offen | Wert         a term with the value `offen` prints as a dashed
--   - =                    placeholder
--   - 47 | Jahr
--   :::
--
--   ::: signature          table, one column per party, one row per line:
--   | Name | Name 2 |      name, role, company; each column prints with a
--   | Rolle | Rolle 2 |    signature line and the data lines below it
--   | Firma | Firma 2 |
--   :::
--
--   ::: cover-bottom       content anchored at the bottom of the current
--   ...                    page; the page breaks after it
--   :::
--
--   ::: title-page         legacy cover request. The filter consumes the
--   (content optional)     block; the cover prints unless an explicit
--                          `titlepage` Boolean suppresses it.
--
-- Comment markers (CLI renders only; raw HTML never passes the web route):
--   <!-- pagebreak -->                       break to the next page
--   <!-- landscape -->                       the next block prints landscape
--   <!-- landscape-start --> ... <!-- landscape-end -->
--                                            the blocks between print landscape
--
-- Web policy: the filter drops every attribute of a fenced div or span and
-- keeps only the component class names it knows. A pad on the web route
-- therefore cannot carry event handlers or styles into the document through
-- the div syntax. On the CLI route the filter keeps unknown divs untouched.

-- The classes this filter rewrites or sanitizes. Everything else passes.
local component_classes = {
  "columns", "columns-outer", "kpi-grid", "formula", "cover-bottom",
  "signature", "lead", "pullquote", "highlight", "highlight-accent",
  "sidebar", "fineprint", "caption", "note", "tip", "warning", "danger",
  "error", "title-page",
}

local function is_component_class(name)
  for _, known in ipairs(component_classes) do
    if name == known then return true end
  end
  return false
end

-- Reduce a div to its first recognized class, or nil when unknown.
local function component_class(el)
  for _, name in ipairs(el.classes) do
    if is_component_class(name) then return name end
  end
  return nil
end

-- True when a block is the column separator: a thematic break or a
-- paragraph that holds only `///`.
local function is_separator(block)
  if block.t == "HorizontalRule" then return true end
  if block.t == "Para" and #block.content == 1
     and block.content[1].t == "Str" and block.content[1].text == "///" then
    return true
  end
  return false
end

-- Split a block list on separators and wrap each section into a div.
local function split_sections(blocks, inner_class)
  local sections = pandoc.List()
  local current = pandoc.List()
  for _, block in ipairs(blocks) do
    if is_separator(block) then
      sections:insert(pandoc.Div(current, pandoc.Attr("", {inner_class}, {})))
      current = pandoc.List()
    else
      current:insert(block)
    end
  end
  sections:insert(pandoc.Div(current, pandoc.Attr("", {inner_class}, {})))
  return sections
end

-- The inlines of one list item, flattened from its Plain/Para blocks.
local function item_inlines(item)
  local inlines = pandoc.List()
  for _, block in ipairs(item) do
    if block.t == "Plain" or block.t == "Para" then
      inlines:extend(block.content)
    end
  end
  return inlines
end

-- Remove leading and trailing Space inlines from a list.
local function trim_spaces(inlines)
  while #inlines > 0 and inlines[1].t == "Space" do table.remove(inlines, 1) end
  while #inlines > 0 and inlines[#inlines].t == "Space" do table.remove(inlines) end
  return inlines
end

-- Split inlines at the first top-level pipe into value and label. The item
-- syntax is `- value | label`; the pipe of the separator is its own Str.
-- Both parts are trimmed, because the stylesheet sizes the value underline
-- and the open placeholder from the value text.
local function split_value_label(inlines)
  for i, inline in ipairs(inlines) do
    if inline.t == "Str" then
      local head, tail = inline.text:match("^(.-)%|(.-)$")
      if head ~= nil then
        head = head:match("^%s*(.-)%s*$") or ""
        local value = pandoc.List()
        local label = pandoc.List()
        for j = 1, i - 1 do value:insert(inlines[j]) end
        if head ~= "" then value:insert(pandoc.Str(head)) end
        for j = i + 1, #inlines do label:insert(inlines[j]) end
        if tail ~= "" then label:insert(1, pandoc.Str(tail:match("^%s*(.-)%s*$"))) end
        return trim_spaces(value), trim_spaces(label)
      end
    end
  end
  return inlines, nil
end

-- The plain text of the value part, used to spot operators and `offen`.
local function value_text(inlines)
  local text = {}
  for _, inline in ipairs(inlines) do
    if inline.t == "Str" then text[#text + 1] = inline.text end
  end
  return table.concat(text, "")
end

-- One tile or term: a div with the value paragraph and, when present, the
-- label paragraph. Paragraphs, not plain blocks: the writer wraps a Para
-- in a <p> element, and the stylesheet styles the value and the label as
-- separate children of the tile.
local function value_label_div(classes, value, label)
  local blocks = pandoc.List()
  blocks:insert(pandoc.Para(value))
  if label and #label > 0 then blocks:insert(pandoc.Para(label)) end
  return pandoc.Div(blocks, pandoc.Attr("", classes, {}))
end

-- kpi-grid: one KPI tile per bullet item.
local function kpi_children(el)
  local divs = pandoc.List()
  for _, block in ipairs(el.content) do
    if block.t == "BulletList" then
      for _, item in ipairs(block.content) do
        local value, label = split_value_label(item_inlines(item))
        divs:insert(value_label_div({"kpi"}, value, label))
      end
    end
  end
  return divs
end

-- formula: terms, operators, the result term, and the open placeholder.
local function formula_children(el)
  local divs = pandoc.List()
  local operators = {["×"] = true, ["*"] = true, ["÷"] = true, ["/"] = true,
                     ["+"] = true, ["−"] = true, ["-"] = true, ["="] = true}
  local next_is_result = false
  for _, block in ipairs(el.content) do
    if block.t == "BulletList" then
      for _, item in ipairs(block.content) do
        local value, label = split_value_label(item_inlines(item))
        local text = value_text(value)
        if label == nil and operators[text] then
          divs:insert(value_label_div({"term-operator"}, value, nil))
          next_is_result = (text == "=")
        else
          local classes = {"term"}
          if next_is_result then
            classes[#classes + 1] = "term-result"
          elseif text:lower() == "offen" then
            classes[#classes + 1] = "term-open"
          end
          divs:insert(value_label_div(classes, value, label))
          next_is_result = false
        end
      end
    end
  end
  return divs
end

-- The data lines of one party as paragraphs: name, role, company. Table
-- cells carry their lines as Plain blocks, which the HTML writer prints as
-- bare text and glues together; Para blocks print as one <p> per line.
local function signature_data_div(blocks)
  local paras = pandoc.List()
  for _, block in ipairs(blocks) do
    if block.t == "Plain" then
      paras:insert(pandoc.Para(block.content))
    else
      paras:insert(block)
    end
  end
  return pandoc.Div(paras, pandoc.Attr("", {"signature-data"}, {}))
end

-- One party: the fields row with a narrow date field and a wider signature
-- column, and the party's data lines inside the signature column. The
-- column is the layout parent of both the field and the lines, so they
-- share one left edge and the name prints below the signature line, like
-- the reference layouts do.
local function signature_party_div(blocks)
  local sign_column = pandoc.Div(
    {
      pandoc.Div({}, pandoc.Attr("", {"signature-sign"}, {})),
      signature_data_div(blocks),
    },
    pandoc.Attr("", {"signature-sign-column"}, {})
  )
  local fields = pandoc.Div(
    {
      pandoc.Div({}, pandoc.Attr("", {"signature-date"}, {})),
      sign_column,
    },
    pandoc.Attr("", {"signature-fields"}, {})
  )
  return pandoc.Div({fields}, pandoc.Attr("", {"signature-party"}, {}))
end

-- signature: one party div per table column. Each party prints the two
-- fields first (a narrow "Datum, Ort" field and a wider "Unterschrift"
-- field, side by side and left-weighted) and the party's data lines below
-- the signature field, like the reference layouts. The renderer generates
-- the fields, so the table carries only the data lines (name, role,
-- company, prefill text).
local function signature_children(el)
  local columns = pandoc.List() -- one list of block lists per party
  local rows = pandoc.List()
  for _, body in ipairs(el.content) do
    if body.t == "Table" then
      -- The header row: when the Markdown carries a `---` separator line,
      -- pandoc turns the row above it into the table head, and the head
      -- prints first.
      for _, row in ipairs(body.head.rows) do rows:insert(row) end
      for _, section in ipairs(body.bodies) do
        for _, row in ipairs(section.head) do rows:insert(row) end
        for _, row in ipairs(section.body) do rows:insert(row) end
        for _, row in ipairs(section.foot or {}) do rows:insert(row) end
      end
    end
  end
  for _, row in ipairs(rows) do
    for i, cell in ipairs(row.cells) do
      if columns[i] == nil then columns[i] = pandoc.List() end
      -- A cell holds the blocks of one table cell; each block is one line
      -- of the party block. Empty cells contribute nothing, so the line
      -- positions across the parties stay aligned.
      for _, block in ipairs(cell.content) do
        columns[i]:insert(block)
      end
    end
  end
  local divs = pandoc.List()
  for _, blocks in ipairs(columns) do
    -- Pandoc sizes a pipe table by its separator line, so a one-column
    -- table written with a two-segment separator carries an empty second
    -- column. A column without data lines is that artifact, not a party.
    if #blocks > 0 then
      divs:insert(signature_party_div(blocks))
    end
  end
  return divs
end

-- The web route sets this variable before pandoc runs. The filter then
-- strips the attributes of every div and span, because a pad is untrusted
-- input: the fenced div syntax can otherwise carry event handlers or styles
-- into the printed document. Classes survive, so the styling hooks of the
-- highlighting (kw, st, ...) and of the components keep working.
local WEB_POLICY = os.getenv("RENDERKNECHT_WEB_POLICY") == "1"

-- Task lists: swap the box character that the task_lists reader puts at
-- the head of the first block for wrapper divs whose classes the print
-- stylesheet draws. Only that character is removed; the rest of the item
-- keeps its block structure, so nested lists and following paragraphs
-- survive inside the item.
local function transform_task_list(el)
  local is_task = false
  local items = pandoc.List()
  for _, item in ipairs(el.content) do
    local state = nil
    local first = item[1]
    if first ~= nil and (first.t == "Plain" or first.t == "Para")
       and #first.content > 0 and first.content[1].t == "Str" then
      if first.content[1].text == "☐" then
        state = "task-open"
        is_task = true
      elseif first.content[1].text == "☒" then
        state = "task-done"
        is_task = true
      end
      if state then
        table.remove(first.content, 1)
        while #first.content > 0 and first.content[1].t == "Space" do
          table.remove(first.content, 1)
        end
        -- The label was the only content of the first block; drop the
        -- empty block so the following blocks keep their spacing.
        if #first.content == 0 then table.remove(item, 1) end
      end
    end
    if state then
      items:insert({pandoc.Div(item, pandoc.Attr("", {state}, {}))})
    else
      items:insert(item)
    end
  end
  if is_task then
    return pandoc.Div({pandoc.BulletList(items)}, pandoc.Attr("", {"task-list"}, {}))
  end
  return nil
end

-- Div filter: rewrite the component divs, sanitize recognized divs.
function Div(el)
  local name = component_class(el)
  if name == nil then
    if WEB_POLICY and #el.attributes > 0 then
      el.attributes = {}
      return el
    end
    return nil
  end

  -- Only the component class survives; attributes never do.
  el.attr = pandoc.Attr("", {name}, {})

  if name == "columns" or name == "columns-outer" then
    el.content = split_sections(el.content, "column")
  elseif name == "cover-bottom" then
    el.content = split_sections(el.content, "column")
    -- The anchored block itself is out of the page flow, so its own
    -- break-after would not fire. A sibling in the normal flow carries the
    -- page break; see the .pagebreak and .cover-bottom rules.
    local pagebreak = pandoc.Div({}, pandoc.Attr("", {"pagebreak"}, {}))
    return {el, pagebreak}
  elseif name == "kpi-grid" then
    el.content = kpi_children(el)
  elseif name == "formula" then
    el.content = formula_children(el)
  elseif name == "signature" then
    el.content = signature_children(el)
  end
  return el
end

-- BulletList filter: task lists swap the box characters for wrapper divs
-- whose classes the print stylesheet draws.
function BulletList(el)
  return transform_task_list(el)
end

-- Span filter: on the web route a span loses its attributes, for the same
-- reason as the divs above. Classes survive, so the token classes of the
-- syntax highlighting keep their colors.
function Span(el)
  if WEB_POLICY and #el.attributes > 0 then
    el.attributes = {}
    return el
  end
  return nil
end

-- The marker text of a raw HTML block, or nil. Only the exact one-line
-- comment form counts.
local function marker_text(block)
  if block.t ~= "RawBlock" or block.format ~= "html" then return nil end
  return block.text:match("^%s*<!%-%-%s*([%w%-]+)%s*%-%-%>%s*$")
end

-- Document pass: wrap the landscape marker ranges into real divs. The
-- single `<!-- landscape -->` marker wraps exactly the next block; the
-- start/end pair wraps everything between. A missing end marker ends the
-- section at the end of the document. The pass also records whether the
-- document carries a `title-page` div, and drops that div from the body:
-- the template prints the title page from the metadata alone, so the body
-- carries only the page-break companion that starts the next page.
function Pandoc(doc)
  local blocks = pandoc.List()
  local i = 1
  while i <= #doc.blocks do
    local block = doc.blocks[i]
    local marker = marker_text(block)
    if marker == "landscape" then
      if doc.blocks[i + 1] ~= nil then
        blocks:insert(pandoc.Div({doc.blocks[i + 1]}, pandoc.Attr("", {"landscape"}, {})))
        i = i + 2
      else
        i = i + 1
      end
    elseif marker == "landscape-start" then
      local inner = pandoc.List()
      i = i + 1
      while i <= #doc.blocks do
        if marker_text(doc.blocks[i]) == "landscape-end" then
          i = i + 1
          break
        end
        inner:insert(doc.blocks[i])
        i = i + 1
      end
      blocks:insert(pandoc.Div(inner, pandoc.Attr("", {"landscape"}, {})))
    else
      blocks:insert(block)
      i = i + 1
    end
  end
  -- The title page is a template-level page. The renderer resolves the
  -- explicit Boolean levels of the `titlepage` switch before pandoc runs
  -- and carries the decision as `titlepage` metadata; the template prints
  -- the cover from the `cover-page` flag. The filter owns the legacy
  -- level: it consumes every `::: title-page` div in the parsed blocks and
  -- raises the flag only when no explicit Boolean applies, so an explicit
  -- `false` suppresses the cover, at most one cover prints, and a fence
  -- quoted inside a code block never prints one. Pandoc's block parser
  -- decides what a div is, so the bracketed `::: {.title-page}` form and a
  -- longer fence such as `:::: title-page` count like the plain form.
  --
  -- First, drop the metadata that a YAML block in the document body could
  -- carry. Pandoc parses body blocks into the same metadata map as the
  -- front matter and hands the map to the template under the same names as
  -- the renderer's variables, so a body block could otherwise fake a cover
  -- flag or a brand color. The renderer's preparation already strips these
  -- names from the front matter, and the web allowlist excludes them; this
  -- pass covers the body blocks of a CLI render. The names mirror
  -- RESERVED_PRINT_VARIABLES in util/pandoc_wrapper.py; the branding test
  -- compares both lists. `titlepage` is not in the list: the map cannot
  -- tell the renderer's `--metadata` value from a parsed one. The builder
  -- always sends the command-line value, so clearing the key would erase
  -- the resolved decision; the command-line value overrides every parsed
  -- one, body blocks included, on its own.
  local reserved_metadata = {
    "cover-page", "cover-color", "cover-rule-color", "cover-text-color",
    "cover-logo-svg", "footer-logo-svg",
    "brand-accent", "brand-link", "brand-tint",
    "has-title-page",
  }
  for _, name in ipairs(reserved_metadata) do
    doc.meta[name] = nil
  end
  local legacy_cover = false
  local kept = pandoc.List()
  for _, block in ipairs(blocks) do
    if block.t == "Div" and component_class(block) == "title-page" then
      legacy_cover = true
    else
      kept:insert(block)
    end
  end
  doc.blocks = kept
  -- Pandoc hands a metadata Boolean to Lua as a plain boolean; every other
  -- value arrives in another shape. The builder always sends
  -- `--metadata titlepage`, and the command-line value overrides every
  -- parsed value, body blocks included: a Boolean here is therefore the
  -- renderer's own resolved decision, and a string is the defer value
  -- that leaves the cover to the legacy blocks consumed above.
  local switch = doc.meta["titlepage"]
  if legacy_cover and type(switch) ~= "boolean" then
    doc.meta["cover-page"] = pandoc.MetaBool(true)
  end
  return doc
end

-- RawBlock filter: the pagebreak marker becomes an empty div that the print
-- stylesheet turns into a page break. The landscape markers are handled in
-- the document pass above. The web route drops raw HTML before this filter
-- sees it, so the markers are a CLI-only syntax by construction.
function RawBlock(el)
  if el.format ~= "html" then return nil end
  if marker_text(el) == "pagebreak" then
    return pandoc.Div({}, pandoc.Attr("", {"pagebreak"}, {}))
  end
  return nil
end
