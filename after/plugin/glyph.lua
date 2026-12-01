vim.filetype.add({
    extension = { ephn = 'ephn', ivun = 'ivun', glyph = 'glyph' },
})

local plugin_path = debug.getinfo(1, 'S').source:sub(2)
local config_dir = vim.fn.fnamemodify(plugin_path, ':p:h:h:h')
local config = {
    name = 'glyph',
    cmd = { 'python3', '-B', config_dir .. '/external/glyph/server.py' },
}

local group = vim.api.nvim_create_augroup('Glyph', { clear = true })
vim.api.nvim_create_autocmd('FileType', {
    group = group,
    pattern = { 'ephn', 'ivun', 'glyph', 'markdown', 'pandoc' },
    callback = function(event)
        vim.lsp.start(config, { bufnr = event.buf })
    end,
})
