if vim.fn.executable('quint-language-server') ~= 1 then
    return
end

vim.treesitter.language.register('markdown', 'pandoc')

local group = vim.api.nvim_create_augroup('QuintMarkdown', { clear = true })
local query = [[
    (fenced_code_block
      (info_string (language) @_language)
      (code_fence_content) @injection.content
      (#eq? @_language "quint")
      (#set! injection.language "quint"))
]]

local function activate(bufnr)
    if not vim.api.nvim_buf_is_loaded(bufnr) then
        return
    end
    local ft = vim.bo[bufnr].filetype
    if ft ~= 'markdown' and ft ~= 'pandoc' then
        return
    end
    local path = vim.api.nvim_buf_get_name(bufnr)
    -- Otter removes the projection path on exit, even with disk writes off.
    if path == '' or vim.uv.fs_lstat(path .. '.otter.qnt') then
        return
    end
    if not vim.treesitter.language.add('markdown') then
        return
    end

    local otter = require('otter')
    local raft = require('otter.keeper').rafts[bufnr]
    if not raft or not raft.buffers.quint then
        vim.api.nvim_buf_call(bufnr, function()
            otter.activate({ 'quint' }, false, false, query)
        end)
    end
end

vim.api.nvim_create_autocmd('FileType', {
    group = group,
    pattern = { 'markdown', 'pandoc' },
    callback = function(event)
        local bufnr = event.buf
        local bridge = ('otter-ls[%d]'):format(bufnr)
        vim.api.nvim_clear_autocmds({ group = group, buffer = bufnr })
        vim.api.nvim_create_autocmd('LspAttach', {
            group = group,
            buffer = bufnr,
            callback = function(attached)
                local client = vim.lsp.get_client_by_id(attached.data.client_id)
                if not client or client.name ~= bridge then
                    client = vim.lsp.get_clients({
                        name = bridge, bufnr = bufnr,
                    })[1]
                end
                if client then
                    require('xy0.lsp.quint').on_attach(client, bufnr)
                end
            end,
        })
        local events = { 'BufEnter', 'InsertLeave', 'BufWritePost' }
        vim.api.nvim_create_autocmd(events, {
            group = group,
            buffer = bufnr,
            callback = function()
                activate(bufnr)
            end,
        })
        vim.schedule(function()
            activate(bufnr)
        end)
    end,
})
