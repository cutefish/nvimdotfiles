vim.filetype.add({ extension = { qnt = "quint" } })

vim.g["pandoc#syntax#codeblocks#embeds#langs"] = { "quint", "json" }

vim.g["pandoc#syntax#conceal#blacklist"] = {
    --"titleblock",
    "image",
    "block",
    "subscript",
    "superscript",
    "strikeout",
    -- "atx",
    -- "codeblock_start",
    -- "codeblock_delim",
    "footnote",
    "definition",
    "list",
    "newline",
    "dashes",
    "ellipses",
    -- "quotes",
    -- "inlinecode",
    "inlinemath",
}

vim.g["pandoc#toc#close_after_navigating"] = 0
