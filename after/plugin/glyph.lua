local notations = { ephn = 'ephn', ivun = 'ivun' }
vim.filetype.add({ extension = notations })

local languages = table.concat(vim.tbl_keys(notations), [[\|]])
local fence = [[^ \{0,3}\%(`\{3,}\|\~\{3,}\)[ \t]*\%(]]
    .. languages .. [[\)\%($\|\s\)]]

local plugin_path = debug.getinfo(1, 'S').source:sub(2)
local config_dir = vim.fn.fnamemodify(plugin_path, ':p:h:h:h')
local config = {
    name = 'glyph',
    cmd = { 'python3', '-B', config_dir .. '/external/glyph/server.py' },
}

local function start(bufnr)
    local filetype = vim.bo[bufnr].filetype
    if filetype == 'markdown' or filetype == 'pandoc' then
        if #vim.lsp.get_clients({ bufnr = bufnr, name = config.name }) > 0 then
            return
        end
        local has_fence = vim.api.nvim_buf_call(bufnr, function()
            return vim.fn.search(fence, 'nwc') > 0
        end)
        if not has_fence then
            return
        end
    elseif not notations[filetype] then
        return
    end

    vim.lsp.start(config, { bufnr = bufnr })
end

local group = vim.api.nvim_create_augroup('Glyph', { clear = true })
vim.api.nvim_create_autocmd('FileType', {
    group = group,
    pattern = { 'ephn', 'ivun', 'markdown', 'pandoc' },
    callback = function(event)
        start(event.buf)
    end,
})
vim.api.nvim_create_autocmd('BufWritePost', {
    group = group,
    pattern = { '*.md', '*.markdown', '*.pandoc' },
    callback = function(event)
        start(event.buf)
    end,
})
