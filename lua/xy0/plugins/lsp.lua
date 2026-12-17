return {
    { "neovim/nvim-lspconfig" },
    { "mfussenegger/nvim-jdtls" },
    { "mfussenegger/nvim-dap" },
    { "nvim-lua/lsp-status.nvim" },
    {
        "jmbuhr/otter.nvim",
        -- This release can extract fenced code without a Quint parser.
        tag = "v2.13.4",
        lazy = true,
        opts = { extensions = { quint = "qnt" } },
    },
}
