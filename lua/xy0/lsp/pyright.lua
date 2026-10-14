local M = {}
local util = require("xy0.util")
local lsputil = require("xy0.lsp.util")
local lspstatus = require('lsp-status')
function M.setup()
    vim.lsp.config('pyright', {
        cmd = { "pyright-langserver", "--stdio" },
        filetypes = { "python" },
        root_dir = util.get_root,
        on_attach = function(client, bufnr)
            lspstatus.on_attach(client)
            lsputil.on_attach(bufnr)
            vim.keymap.set("n", "gl", vim.diagnostic.open_float,
                { noremap = true, silent = true, buffer = bufnr })
        end,
        capabilities = lsputil.get_capabilities(),
    })
end

return M
