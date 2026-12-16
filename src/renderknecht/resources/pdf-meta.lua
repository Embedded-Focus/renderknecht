-- Plain text for the metadata fields that feed the PDF info dictionary.
-- Pandoc parses metadata values as Markdown, so inline markup in the
-- subject or in a keyword would leak HTML tags into the metadata tag of
-- the print template and from there into the PDF. The filter replaces
-- both fields with their plain text (pandoc.utils.stringify) before the
-- template is filled. The keywords value arrives either as one Inlines
-- value (a scalar keyword, parsed as inline content) or as a List of
-- Inlines (a keyword list); each form is stringified on its own level,
-- so a scalar stays one keyword and no inline becomes a keyword of its
-- own. Any other metadata type (a boolean, for example) stays untouched,
-- so the template writes it as before and the filter cannot crash on it.
local function plain_keywords(value)
  local kind = pandoc.utils.type(value)
  if kind == "Inlines" then
    -- A scalar keyword parsed as inline content: one keyword, once.
    return pandoc.MetaString(pandoc.utils.stringify(value))
  end
  if kind ~= "List" then
    return value
  end
  local keywords = pandoc.List()
  for _, keyword in ipairs(value) do
    keywords:insert(pandoc.MetaString(pandoc.utils.stringify(keyword)))
  end
  return keywords
end

local function meta_to_plain_text(meta)
  if meta.subject then
    meta.subject = pandoc.MetaString(pandoc.utils.stringify(meta.subject))
  end
  if meta.keywords then
    meta.keywords = plain_keywords(meta.keywords)
  end
  return meta
end

return {{Meta = meta_to_plain_text}}
