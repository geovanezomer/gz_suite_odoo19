# Copyright (C) NexGen Solutions
import ast
import logging

from lxml import etree

from odoo import api, models

_logger = logging.getLogger(__name__)


def _combine_modifier(node, attr, expr):
    """ OR-combine a view modifier (invisible/readonly/required/column_invisible)
    already present on ``node`` with ``expr`` ("1" to force, or a Python expr). """
    existing = node.get(attr)
    if expr == '1' or existing in ('1', 'True'):
        node.set(attr, '1')
    elif not existing or existing in ('0', 'False'):
        node.set(attr, expr)
    else:
        node.set(attr, '(%s) or (%s)' % (existing, expr))


def _merge_options(node, extra):
    """ Merge ``extra`` dict into the node's ``options`` attribute. """
    options = {}
    raw = node.get('options')
    if raw:
        try:
            options = ast.literal_eval(raw)
            if not isinstance(options, dict):
                return
        except Exception:  # noqa: BLE001 - leave complex/dynamic options untouched
            return
    options.update(extra)
    node.set('options', repr(options))


def _domain_to_condition(domain_str):
    """ Parse a domain string and convert it into a Python expression for UI modifiers. """
    if not domain_str or not str(domain_str).strip().startswith('['):
        return domain_str
    try:
        domain = ast.literal_eval(domain_str)
        if not isinstance(domain, list):
            return domain_str
    except Exception:
        return domain_str

    stack = []
    for item in reversed(domain):
        if item == '!':
            if stack:
                expr = stack.pop()
                stack.append(f"not ({expr})")
        elif item == '|':
            if len(stack) >= 2:
                expr1 = stack.pop()
                expr2 = stack.pop()
                stack.append(f"({expr1} or {expr2})")
        elif item == '&':
            if len(stack) >= 2:
                expr1 = stack.pop()
                expr2 = stack.pop()
                stack.append(f"({expr1} and {expr2})")
        elif isinstance(item, (tuple, list)) and len(item) == 3:
            field, op, val = item
            if op == '=':
                op = '=='
            elif op not in ('==', '!=', '>', '<', '>=', '<=', 'in', 'not in'):
                # Fallback for unsupported JS client-side evaluation operators
                pass
            if isinstance(val, str):
                val = f"'{val}'"
            elif val is True:
                val = "True"
            elif val is False:
                val = "False"
            elif val is None:
                val = "False"
            stack.append(f"{field} {op} {val}")

    if len(stack) == 1:
        return stack[0]
    elif len(stack) > 1:
        return " and ".join(reversed(stack))
    return ''


class Base(models.AbstractModel):
    _inherit = 'base'

    # ------------------------------------------------------------------
    @api.model
    def get_view(self, view_id=None, view_type='form', **options):
        result = super().get_view(view_id, view_type, **options)
        if self.env.su:
            return result

        rules = self.env['access.management']._rules_for_user(self.env.uid)
        read_only = self.env.user.sudo().access_read_only
        if not rules and not read_only:
            return result

        model = result.get('model') or self._name
        try:
            root = etree.fromstring(result['arch'])
        except Exception:  # noqa: BLE001
            return result

        self._access_management_apply_fields(root, rules, model, view_type)
        self._access_management_apply_elements(root, rules, model, view_type)
        self._access_management_apply_root_attrs(root, rules, model, view_type, read_only)
        self._access_management_apply_chatter(root, rules, model)
        self._access_management_apply_search(root, rules, model, view_type)

        result['arch'] = etree.tostring(root, encoding='unicode')
        return result

    @api.model
    @api.readonly
    def get_views(self, views, options=None):
        result = super().get_views(views, options=options)
        if self.env.su or not (options or {}).get('toolbar'):
            return result

        rules = self.env['access.management']._rules_for_user(self.env.uid)
        if not rules:
            return result
        hidden_reports = self.env['access.management']._hidden_action_ids_for_user(
            self.env.uid, model_name=self._name, action_field='report_ids',
        )
        hidden_actions = self.env['access.management']._hidden_action_ids_for_user(
            self.env.uid, model_name=self._name,
        ) - hidden_reports

        model_hide_print = False
        model_hide_action = False
        for line in rules.model_access_ids:
            if line.model_name == self._name:
                if line.hide_print:
                    model_hide_print = True
                if line.hide_action:
                    model_hide_action = True

        global_hide_print = any(r.global_hide_print for r in rules) or model_hide_print
        global_hide_action = any(r.global_hide_action for r in rules) or model_hide_action

        if not hidden_reports and not hidden_actions and not global_hide_print and not global_hide_action:
            return result

        for view in result.get('views', {}).values():
            toolbar = view.get('toolbar')
            if not toolbar:
                continue
            if global_hide_print and 'print' in toolbar:
                toolbar['print'] = []
            elif hidden_reports and toolbar.get('print'):
                toolbar['print'] = [a for a in toolbar['print'] if a.get('id') not in hidden_reports]

            if global_hide_action and 'action' in toolbar:
                toolbar['action'] = []
            elif hidden_actions and toolbar.get('action'):
                toolbar['action'] = [a for a in toolbar['action'] if a.get('id') not in hidden_actions]
        return result

    # ------------------------------------------------------------------
    def _access_management_apply_fields(self, root, rules, model, view_type):
        inv_attr = 'column_invisible' if view_type == 'list' else 'invisible'
        for line in rules.field_access_ids:
            if line.model_name != model:
                continue
            nodes = root.xpath('.//field[@name=$name]', name=line.field_name)
            for node in nodes:
                inv_cond = _domain_to_condition(line.invisible_condition) if line.invisible_condition else False
                if line.is_invisible:
                    _combine_modifier(node, inv_attr, inv_cond or '1')
                elif inv_cond:
                    _combine_modifier(node, inv_attr, inv_cond)
                
                ro_cond = _domain_to_condition(line.readonly_condition) if line.readonly_condition else False
                if line.is_readonly:
                    _combine_modifier(node, 'readonly', ro_cond or '1')
                elif ro_cond:
                    _combine_modifier(node, 'readonly', ro_cond)
                
                req_cond = _domain_to_condition(line.required_condition) if line.required_condition else False
                if line.is_required:
                    _combine_modifier(node, 'required', req_cond or '1')
                elif req_cond:
                    _combine_modifier(node, 'required', req_cond)
                extra = {}
                if line.remove_external_link:
                    extra['no_open'] = True
                if line.no_create:
                    extra['no_create'] = True
                    extra['no_quick_create'] = True
                if extra:
                    _merge_options(node, extra)
                if line.domain:
                    node.set('domain', line.domain)

    def _access_management_apply_elements(self, root, rules, model, view_type):
        tag_by_type = {'button': 'button', 'page': 'page', 'field': 'field'}
        global_refs = {
            g_el.element_ref.strip() 
            for rule in rules 
            for g_el in rule.global_element_ids 
            if g_el.element_ref and g_el.view_type in ('any', view_type)
        }
        for ref in global_refs:
            for tag in ('button', 'page', 'a'):
                for node in root.xpath(
                        './/%s[@name=$ref or @string=$ref or @title=$ref]' % tag,
                        ref=ref):
                    _combine_modifier(node, 'invisible', '1')
        for line in rules.element_access_ids:
            if line.model_name != model:
                continue
            if line.view_type not in ('any', view_type):
                continue
            expr = line.invisible_condition or '1'
            if expr != '1':
                expr = _domain_to_condition(expr)
            ref = line.element_ref
            tag = tag_by_type.get(line.element_type, '*')
            # match by name attribute or by visible string/label
            nodes = root.xpath(
                './/%s[@name=$ref or @string=$ref]' % tag, ref=ref)
            if not nodes and line.element_type == 'kanban_link':
                nodes = root.xpath('.//a[@name=$ref or @type=$ref]', ref=ref)
            for node in nodes:
                _combine_modifier(node, 'invisible', expr)

    def _access_management_apply_root_attrs(self, root, rules, model, view_type, read_only):
        if root.tag not in ('form', 'list', 'kanban', 'tree'):
            return
        lines = rules.model_access_ids.filtered(lambda l: l.model_name == model)
        global_hide_import = any(r.global_hide_import for r in rules)
        global_hide_export = any(r.global_hide_export for r in rules)
        global_hide_delete = any(r.global_hide_delete for r in rules)
        if read_only:
            root.set('create', '0')
            root.set('edit', '0')
            root.set('delete', '0')
            root.set('duplicate', '0')
            if view_type == 'list':
                root.set('export_xlsx', '0')
        if global_hide_delete:
            root.set('delete', '0')
        if global_hide_export and view_type == 'list':
            root.set('export_xlsx', '0')
        if global_hide_import and view_type in ('list', 'kanban'):
            root.set('import', '0')
        for line in lines:
            if not line.perm_create:
                root.set('create', '0')
            if not line.perm_write:
                root.set('edit', '0')
            if not line.perm_unlink:
                root.set('delete', '0')
            if not line.allow_duplicate:
                root.set('duplicate', '0')
            if not line.allow_export and view_type == 'list':
                root.set('export_xlsx', '0')
            if line.hide_import_button and view_type in ('list', 'kanban'):
                root.set('import', '0')

    def _access_management_apply_chatter(self, root, rules, model):
        hide = any(r.hide_chatter for r in rules) or any(
            line.model_name == model and line.chatter_hide
            for line in rules.model_access_ids)
        if not hide:
            return
        for node in root.xpath('.//chatter'):
            node.getparent().remove(node)
        for node in root.xpath(".//div[contains(@class, 'oe_chatter')]"):
            node.getparent().remove(node)

    def _access_management_apply_search(self, root, rules, model, view_type):
        if view_type != 'search':
            return
        hide_panel = any(r.global_hide_search_panel for r in rules) or any(
            line.model_name == model and line.hide_search_panel
            for line in rules.model_access_ids)
        if hide_panel:
            for node in root.xpath('.//searchpanel'):
                node.getparent().remove(node)
