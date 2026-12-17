local M = {}
local api = vim.api
local ts = vim.treesitter

local declarations = [[
    (type_alias
      (qualified_identifier) @owner
      (type (record_type (qualified_identifier) @field)))
]]

local function source_tree(bufnr)
    local source = bufnr
    if vim.bo[bufnr].filetype ~= 'quint' then
        local keeper = require('otter.keeper')
        local raft = keeper.rafts[bufnr]
        source = raft and raft.buffers.quint
        if not source then
            return
        end
        keeper.sync_raft(bufnr)
    end
    local parser = ts.get_parser(source, 'quint', { error = false })
    local tree = parser and parser:parse()[1]
    if tree then
        return source, tree:root()
    end
end

local function offset(bufnr, source, row)
    if source == bufnr then
        return 0
    end
    return require('otter.keeper').get_leading_offset(row, bufnr)
end

function M.symbols(bufnr)
    local source, root = source_tree(bufnr)
    local items = {}
    if not root then
        return items
    end

    local query = ts.query.parse('quint', declarations)
    for _, match in query:iter_matches(root, source) do
        local owner, field = match[1][1], match[2][1]
        local row, col = field:start()
        local name = ts.get_node_text(owner, source) .. '.'
            .. ts.get_node_text(field, source)
        items[#items + 1] = {
            bufnr = bufnr,
            text = '[Field] ' .. name,
            lnum = row + 1,
            col = col + offset(bufnr, source, row) + 1,
        }
    end
    return items
end

local function identifier_at(bufnr, cursor)
    local source, root = source_tree(bufnr)
    if not root then
        return
    end
    local row = cursor[1] - 1
    local col = cursor[2] - offset(bufnr, source, row)
    if col < 0 then
        return
    end
    local node = root:named_descendant_for_range(row, col, row, col + 1)
    if node and node:type() == 'identifier' then
        return source, node
    end
end

function M.is_field(bufnr)
    local _, node = identifier_at(bufnr, api.nvim_win_get_cursor(0))
    local label = node and node:parent()
    local parent = label and label:parent()
    if not parent or label:type() ~= 'qualified_identifier' then
        return false
    end
    local kind = parent:type()
    if kind == 'ufcs_right_hand_side' then
        return true
    end
    local following = label:next_sibling()
    return (kind == 'record_type' or kind == 'record_literal')
        and following ~= nil and following:type() == ':'
end

local function access_at(bufnr, cursor)
    local source, node = identifier_at(bufnr, cursor)
    local name = node and node:parent()
    local rhs = name and name:parent()
    if not rhs or rhs:type() ~= 'ufcs_right_hand_side' then
        return
    end
    local expr = rhs:parent():named_child(0)
    local receiver = expr and expr:named_child(0)
    if receiver and receiver:type() == 'qualified_identifier' then
        local receiver_row, receiver_col = receiver:start()
        local field_name = ts.get_node_text(node, source)
        local receiver_name = ts.get_node_text(receiver, source)
        return field_name, receiver_name, receiver_row,
            receiver_col + offset(bufnr, source, receiver_row)
    end
end

local function hover_text(result)
    return result and result.contents and result.contents.value or ''
end

function M.definition(client, bufnr, fallback)
    local win = api.nvim_get_current_win()
    local cursor = api.nvim_win_get_cursor(win)
    local field, receiver, row, col = access_at(bufnr, cursor)
    if not field then
        fallback()
        return
    end

    local tick = api.nvim_buf_get_changedtick(bufnr)
    local encoding = client.offset_encoding
    local function still_at_field()
        return api.nvim_get_current_win() == win
            and api.nvim_get_current_buf() == bufnr
            and api.nvim_buf_get_changedtick(bufnr) == tick
            and vim.deep_equal(api.nvim_win_get_cursor(win), cursor)
    end
    local function on_receiver(_, result)
        if not still_at_field() then
            return
        end
        -- The field label alone cannot identify its record type.
        local matches = {}
        local pattern = '%s' .. vim.pesc(receiver)
            .. ': ([A-Za-z_][A-Za-z0-9_:]*)$'
        for code in hover_text(result):gmatch('```quint\n([^\n]+)\n```') do
            local owner = code:match(pattern)
            if owner then
                local label = '[Field] ' .. owner .. '.' .. field
                matches = vim.tbl_filter(function(item)
                    return item.text == label
                end, M.symbols(bufnr))
                break
            end
        end
        if #matches ~= 1 then
            fallback()
            return
        end

        local target = matches[1]
        local target_row, target_col = target.lnum - 1, target.col - 1
        local end_col = target_col + #field
        vim.lsp.util.show_document({
            uri = vim.uri_from_bufnr(bufnr),
            range = {
                start = { line = target_row, character = target_col },
                ['end'] = { line = target_row, character = end_col },
            },
        }, 'utf-8', { reuse_win = true })
    end
    local function on_field(_, result)
        if not still_at_field() then
            return
        end
        if not hover_text(result):find('(field) ' .. field .. ':', 1, true) then
            fallback()
            return
        end
        local params = vim.lsp.util.make_position_params(win, encoding)
        local line = api.nvim_buf_get_lines(bufnr, row, row + 1, false)[1]
        params.position = {
            line = row,
            character = vim.str_utfindex(line, encoding, col, false),
        }
        client:request('textDocument/hover', params, on_receiver, bufnr)
    end
    local params = vim.lsp.util.make_position_params(win, encoding)
    client:request('textDocument/hover', params, on_field, bufnr)
end

return M
