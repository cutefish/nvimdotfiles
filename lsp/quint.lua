return {
    cmd = { 'quint-language-server', '--stdio' },
    filetypes = { 'quint' },
    root_markers = { '.git' },
    capabilities = require('xy0.lsp.util').get_capabilities(),
    on_attach = require('xy0.lsp.quint').on_attach,
}
