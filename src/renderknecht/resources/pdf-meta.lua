-- Plain text for the metadata fields that feed the PDF info dictionary.
-- Pandoc parses metadata values as Markdown, so inline markup in the
-- subject or in a keyword would leak HTML tags into the metadata tag of
-- the print template and from there into the PDF. The filter replaces
-- both fields with their plain text (pandoc.utils.stringify) before the
-- template is filled.
local function meta_to_plain_text(meta)
  if meta.subject then
    meta.subject = pandoc.MetaString(pandoc.utils.stringify(meta.subject))
  end
  if meta.keywords then
    local plain_keywords = pandoc.List()
    for _, keyword in ipairs(meta.keywords) do
      plain_keywords:insert(pandoc.MetaString(pandoc.utils.stringify(keyword)))
    end
    meta.keywords = plain_keywords
  end
  return meta
end

return {{Meta = meta_to_plain_text}}
