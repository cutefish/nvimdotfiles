local trace_filetypes = { ephn = 'ephn', ivun = 'ivun', glyph = 'glyph' }
vim.filetype.add({ extension = trace_filetypes })

local plugin_path = debug.getinfo(1, 'S').source:sub(2)
local config_dir = vim.fn.fnamemodify(plugin_path, ':p:h:h:h')
local config = {
    name = 'glyph',
    cmd = { 'python3', '-B', config_dir .. '/external/glyph/server.py' },
}

local function enable_folding(win)
    local options = vim.wo[win][0]
    options.foldexpr = 'v:lua.vim.lsp.foldexpr()'
    options.foldtext = 'foldtext()'
    options.foldlevel = 99
    options.foldmethod = 'expr'
end

local function enable_trace_folding(buf)
    if not trace_filetypes[vim.bo[buf].filetype] then
        return
    end
    for _, win in ipairs(vim.fn.win_findbuf(buf)) do
        local options = vim.wo[win][0]
        if options.foldmethod == 'manual' and options.foldexpr == '0' then
            enable_folding(win)
        end
    end
end

local group = vim.api.nvim_create_augroup('Glyph', { clear = true })
vim.api.nvim_create_autocmd('FileType', {
    group = group,
    pattern = { 'ephn', 'ivun', 'glyph', 'markdown', 'pandoc' },
    callback = function(event)
        vim.lsp.start(config, { bufnr = event.buf })
        enable_trace_folding(event.buf)
        vim.api.nvim_buf_create_user_command(event.buf, 'GlyphFolding', function()
            enable_folding(0)
            vim.wo[0][0].foldenable = true
        end, { desc = 'Use Glyph brace folds in this window' })
    end,
})

vim.api.nvim_create_autocmd('BufWinEnter', {
    group = group,
    callback = function(event)
        enable_trace_folding(event.buf)
    end,
})
