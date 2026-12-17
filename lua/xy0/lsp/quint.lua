local telescope = require('telescope.builtin')
local fields = require('xy0.lsp.quint_fields')
local identifier = '[A-Za-z_][A-Za-z0-9_]*'
local M = {}

local function search_symbols(client, bufnr)
    if client:supports_method('workspace/symbol', bufnr) then
        telescope.lsp_dynamic_workspace_symbols()
        return
    end

    local declarations = 'module|type|const|var|val|def|action|temporal|run|'
        .. 'nondet|assume|invariant|observation'
    local prefix = ([[^[ \t]*(?:pure[ \t]+)?(?:%s)[ \t]+]]):format(declarations)
    local filename = vim.api.nvim_buf_get_name(bufnr)
    telescope.grep_string({
        cwd = client.root_dir or vim.fs.dirname(filename),
        prompt_title = 'Quint Declarations',
        search = prefix .. identifier .. '(?:::' .. identifier .. ')*',
        use_regex = true,
        only_sort_text = true,
        additional_args = { '--glob=*.qnt', '--only-matching' },
    })
end

local function document_symbols(client, bufnr)
    local params = {
        textDocument = vim.lsp.util.make_text_document_params(bufnr),
    }
    if vim.bo[bufnr].filetype ~= 'quint' then
        params.otter = { lang = 'quint' }
    end
    local function show_symbols(err, symbols)
        if vim.api.nvim_get_current_buf() ~= bufnr then
            return
        end
        local items = vim.lsp.util.symbols_to_items(symbols or {}, bufnr,
            client.offset_encoding)
        vim.list_extend(items, fields.symbols(bufnr))
        if #items == 0 then
            local message = err and err.message or 'No Quint symbols found'
            vim.notify(message)
            return
        end
        table.sort(items, function(a, b)
            return a.lnum < b.lnum or (a.lnum == b.lnum and a.col < b.col)
        end)

        local config = require('telescope.config').values
        local opts = { path_display = { 'hidden' } }
        local make_entry = require('telescope.make_entry')
        require('telescope.pickers').new(opts, {
            prompt_title = 'Quint Symbols',
            finder = require('telescope.finders').new_table({
                results = items,
                entry_maker = make_entry.gen_from_lsp_symbols(opts),
            }),
            previewer = config.qflist_previewer(opts),
            sorter = config.generic_sorter(opts),
            push_tagstack_on_edit = true,
        }):find()
    end
    client:request('textDocument/documentSymbol', params, show_symbols, bufnr)
end

local function rename_range(bufnr, encoding, range, name)
    local start, finish = range.start, range['end']
    local lines = vim.api.nvim_buf_get_lines(bufnr, start.line,
        finish.line + 1, false)
    if #lines ~= finish.line - start.line + 1 or #lines == 0 then
        return
    end

    local first = vim.str_byteindex(lines[1], encoding, start.character, false)
    local last = vim.str_byteindex(lines[#lines], encoding, finish.character,
        false)
    lines[#lines] = lines[#lines]:sub(1, last)
    lines[1] = lines[1]:sub(first + 1)
    local text = table.concat(lines, '\n')
    if text == name then
        return range
    end

    -- Quint can report a whole declaration or type application as a reference.
    local prefix, declared, tail = text:match(
        '^(%s*type%s+)(' .. identifier .. ')(.*)$')
    if declared ~= name
        or (not tail:match('^%s*$') and not tail:match('^%s*[%[=]')) then
        local applied = text:match('^(' .. identifier .. ')%s*%[.*%]$')
        if applied ~= name then
            return
        end
        prefix = ''
    end

    local prefix_lines = vim.split(prefix, '\n', { plain = true })
    local row = start.line + #prefix_lines - 1
    local col = #prefix_lines[#prefix_lines]
    if row == start.line then
        col = col + start.character
    end
    return {
        start = { line = row, character = col },
        ['end'] = { line = row, character = col + #name },
    }
end

local function rename_edits(bufnr, encoding, params, locations, name, new_name)
    local edits, seen = {}, {}
    local at_cursor = false
    for _, location in ipairs(locations) do
        if location.uri ~= params.textDocument.uri then
            return nil, 'Quint rename is limited to the current file'
        end
        local range = rename_range(bufnr, encoding, location.range, name)
        if not range then
            return nil, 'A Quint reference did not match ' .. name
        end
        local start, finish = range.start, range['end']
        local pos = params.position
        at_cursor = at_cursor or (pos.line == start.line
            and pos.character >= start.character
            and pos.character < finish.character)
        local key = start.line .. ':' .. start.character
        if not seen[key] then
            seen[key] = true
            edits[#edits + 1] = { range = range, newText = new_name }
        end
    end
    if not at_cursor then
        return nil, 'No Quint symbol found at the cursor'
    end
    return edits
end

local function rename_symbol(client, bufnr)
    if fields.is_field(bufnr) then
        vim.notify('Quint does not support renaming record fields',
            vim.log.levels.WARN)
        return
    end

    -- Quint 0.21.0 expects a declaration's qualifier in its name-only range.
    local name = vim.fn.expand('<cword>')
    local tick = vim.api.nvim_buf_get_changedtick(bufnr)
    local encoding = client.offset_encoding
    local params = vim.lsp.util.make_position_params(0, encoding)
    params.context = { includeDeclaration = true }

    vim.ui.input({ prompt = 'New name: ', default = name }, function(new_name)
        if not new_name or new_name == name then
            return
        end
        if new_name == '_'
            or not new_name:match('^' .. identifier .. '$') then
            vim.notify('Enter a Quint identifier', vim.log.levels.WARN)
            return
        end
        local function on_references(err, locations)
            if err then
                vim.notify(err.message, vim.log.levels.WARN)
                return
            end
            if not vim.api.nvim_buf_is_loaded(bufnr)
                or vim.api.nvim_buf_get_changedtick(bufnr) ~= tick then
                vim.notify('The Quint buffer changed during rename',
                    vim.log.levels.WARN)
                return
            end
            local edits, reason = rename_edits(bufnr, encoding, params,
                locations or {}, name, new_name)
            if not edits then
                vim.notify(reason, vim.log.levels.WARN)
                return
            end
            vim.lsp.util.apply_text_edits(edits, bufnr, encoding)
        end
        -- Otter rewrites request positions and URIs for the projected buffer.
        client:request('textDocument/references', vim.deepcopy(params),
            on_references, bufnr)
    end)
end

function M.on_attach(client, bufnr)
    local opts = { buffer = bufnr, silent = true }
    local standalone = vim.bo[bufnr].filetype == 'quint'
    vim.keymap.set('n', 'gd', function()
        fields.definition(client, bufnr, telescope.lsp_definitions)
    end, opts)
    vim.keymap.set('n', '<space>s', function()
        if standalone then
            search_symbols(client, bufnr)
        else
            document_symbols(client, bufnr)
        end
    end, opts)
    vim.keymap.set('n', '<space>o', function()
        if not standalone then
            local keeper = require('otter.keeper')
            local lang = keeper.get_current_language_context(bufnr)
            if lang ~= 'quint' then
                telescope.lsp_document_symbols()
                return
            end
        end
        document_symbols(client, bufnr)
    end, opts)
    vim.keymap.set('n', '<space>rn', function()
        rename_symbol(client, bufnr)
    end, opts)
end

return M
