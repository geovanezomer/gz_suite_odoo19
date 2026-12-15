import base64
import io
import json
import logging
import re
import zipfile
from datetime import datetime

from odoo import fields, models, release
from odoo.exceptions import AccessError

from .common import (
    CONTENT_REF_PATTERN, FILTER_ID_PATTERN, FILTER_TRANSLATED_FIELDS,
    IMAGE_REF_PATTERN, MENU_TRANSLATED_FIELDS, ORIGINAL_ID_PATTERN,
    VIEW_TRANSLATED_FIELDS, read_translations, xmlid_of,
)

_logger = logging.getLogger(__name__)

FORMAT_VERSION = 2
MODULE_VERSION = '19.0.1.1.0'

# Chaves de integração: só saem no ZIP se quem exporta for administrador.
SECRET_SETTINGS = ('google_maps_api_key', 'plausible_shared_key')


class WebsiteExportWizard(models.TransientModel):
    _name = 'website.export.wizard'
    _description = 'Website Export Wizard'

    website_id = fields.Many2one('website', string='Website', required=True)
    full_clone = fields.Boolean(
        'Clone completo', default=True,
        help="Exporta todas as views específicas do site, inclusive as que só "
             "tiveram opções ligadas/desligadas no editor (estilo de cabeçalho, "
             "rodapé, seletores) e as cópias do tema. Desmarcado, exporta só "
             "páginas e views com HTML editado (comportamento da versão 1.0).")
    export_views = fields.Boolean('Export Views', default=True)
    export_pages = fields.Boolean('Export Pages', default=True)
    export_menus = fields.Boolean('Export Menus', default=True)
    export_attachments = fields.Boolean('Export Images/Media', default=True)
    export_assets = fields.Boolean('Export CSS/JS Assets', default=True)
    export_snippet_filters = fields.Boolean('Export Snippet Filters', default=True)
    export_redirects = fields.Boolean('Export URL Redirects', default=True)
    export_settings = fields.Boolean('Export Website Settings', default=True)

    export_file = fields.Binary('Export File', readonly=True)
    export_filename = fields.Char('Filename', readonly=True)
    export_log = fields.Text('Export Log', readonly=True)
    state = fields.Selection([
        ('configure', 'Configure'),
        ('done', 'Done'),
    ], default='configure')

    def action_export(self):
        self.ensure_one()
        website = self.website_id
        log = []
        # Contexto do site exportado: computes que dependem de website_id
        # respondem pelo site certo, não pelo site "atual" do backend.
        wiz = self.with_context(website_id=website.id)

        zip_buffer = io.BytesIO()
        with zipfile.ZipFile(zip_buffer, 'w', zipfile.ZIP_DEFLATED) as zf:
            attachment_ids = set()
            filter_ids = set()

            def dump(path, payload):
                zf.writestr(path, json.dumps(payload, indent=2, default=str))

            if self.export_views:
                dump('views/views.json',
                     wiz._export_views(website, attachment_ids, filter_ids, log))
            if self.export_pages:
                dump('pages/pages.json', wiz._export_pages(website, attachment_ids))
            if self.export_menus:
                dump('menus/menus.json', wiz._export_menus(website, attachment_ids))
            if self.export_assets:
                dump('assets/assets.json', wiz._export_assets(website, attachment_ids))
            if self.export_snippet_filters:
                dump('snippet_filters/snippet_filters.json',
                     wiz._export_snippet_filters(website, filter_ids, log))
            if self.export_redirects:
                dump('redirects/redirects.json', wiz._export_redirects(website))
            if self.export_settings:
                dump('website_settings.json', wiz._export_website_settings(website, log))
            # Anexos por último: todos os passos anteriores alimentam a coleta.
            if self.export_attachments:
                dump('attachments/attachments.json',
                     wiz._export_attachments(website, attachment_ids, zf, log))

            dump('manifest.json', {
                'format_version': FORMAT_VERSION,
                'source_database': self.env.cr.dbname,
                'source_website': website.name,
                'source_website_id': website.id,
                'export_date': datetime.now().isoformat(),
                'odoo_version': release.major_version,
                'module_version': MODULE_VERSION,
                'theme': website.theme_id.name or False,
                'full_clone': self.full_clone,
            })

        safe_name = re.sub(r'[^\w\-]', '_', website.name)
        self.write({
            'export_file': base64.b64encode(zip_buffer.getvalue()),
            'export_filename': f"website_export_{safe_name}_{datetime.now():%Y%m%d}.zip",
            'export_log': '\n'.join(log) or 'Sem avisos.',
            'state': 'done',
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _scan_refs(self, content, attachment_ids, filter_ids=None):
        """Coleta ids de anexos (e de filtros de snippet) citados no HTML."""
        if not content:
            return
        if isinstance(content, dict):  # valor JSONB: um texto por idioma
            for value in content.values():
                self._scan_refs(value, attachment_ids, filter_ids)
            return
        content = str(content)
        for pattern in (IMAGE_REF_PATTERN, CONTENT_REF_PATTERN):
            attachment_ids.update(int(m.group(1)) for m in pattern.finditer(content))
        attachment_ids.update(int(m.group(2)) for m in ORIGINAL_ID_PATTERN.finditer(content))
        if filter_ids is not None:
            filter_ids.update(int(m.group(2)) for m in FILTER_ID_PATTERN.finditer(content))

    @staticmethod
    def _group_xmlids(groups):
        return [x for x in (xmlid_of(g) for g in groups) if x]

    # ------------------------------------------------------------------
    # Views
    # ------------------------------------------------------------------

    def _export_views(self, website, attachment_ids, filter_ids, log):
        View = self.env['ir.ui.view'].with_context(active_test=False)
        pages = self.env['website.page'].with_context(active_test=False).search([
            ('website_id', '=', website.id),
        ])
        page_view_ids = set(pages.view_id.ids)

        # active_test=False: view desativada no editor também é configuração.
        views = View.search([
            ('website_id', '=', website.id),
            ('type', '=', 'qweb'),
        ])
        if not self.full_clone:
            views = views.filtered(lambda v: v.id in page_view_ids or v.arch_updated)

        is_admin = self.env.user.has_group('base.group_system')
        data = []
        for view in views:
            translations = read_translations(view, VIEW_TRANSLATED_FIELDS)
            self._scan_refs(translations.get('arch_db') or view.arch_db,
                            attachment_ids, filter_ids)
            vals = {
                'id': view.id,
                'name': view.name,
                'key': view.key,
                'arch_db': view.arch_db or '',
                'translations': translations,
                'inherit_id_key': view.inherit_id.key or False,
                'mode': view.mode,
                'active': view.active,
                'priority': view.priority,
                'visibility': view.visibility or False,
                'track': view.track,
                'arch_updated': view.arch_updated,
                'is_page_view': view.id in page_view_ids,
                'group_xmlids': self._group_xmlids(view.group_ids),
            }
            if view.visibility == 'password':
                if is_admin:
                    vals['visibility_password'] = view.sudo().visibility_password
                else:
                    log.append(f"Página com senha '{view.key}': a senha só é "
                               f"exportada por administrador.")
            data.append(vals)
        return data

    # ------------------------------------------------------------------
    # Pages
    # ------------------------------------------------------------------

    def _export_pages(self, website, attachment_ids):
        pages = self.env['website.page'].with_context(active_test=False).search([
            ('website_id', '=', website.id),
        ])
        data = []
        for page in pages:
            self._scan_refs(page.view_id.arch_db, attachment_ids)
            self._scan_refs(page.website_meta_og_img, attachment_ids)
            data.append({
                'id': page.id,
                'name': page.name,
                'url': page.url,
                'view_id_key': page.view_id.key or False,
                'view_id': page.view_id.id,
                # is_published é o campo armazenado; website_published é
                # calculado conforme o site do contexto.
                'is_published': page.is_published,
                'date_publish': page.date_publish,
                'website_indexed': page.website_indexed,
                'is_new_page_template': page.is_new_page_template,
                'website_meta_title': page.website_meta_title or False,
                'website_meta_description': page.website_meta_description or False,
                'website_meta_keywords': page.website_meta_keywords or False,
                'website_meta_og_img': page.website_meta_og_img or False,
                'seo_name': page.seo_name or False,
                'header_overlay': page.header_overlay,
                'header_color': page.header_color or False,
                'header_text_color': page.header_text_color or False,
                'header_visible': page.header_visible,
                'footer_visible': page.footer_visible,
            })
        return data

    # ------------------------------------------------------------------
    # Menus
    # ------------------------------------------------------------------

    def _export_menus(self, website, attachment_ids):
        menus = self.env['website.menu'].search([('website_id', '=', website.id)])
        data = []
        for menu in menus:
            translations = read_translations(menu, MENU_TRANSLATED_FIELDS)
            self._scan_refs(translations.get('mega_menu_content') or menu.mega_menu_content,
                            attachment_ids)
            data.append({
                'id': menu.id,
                'name': menu.name,
                'url': menu.url,
                'sequence': menu.sequence,
                'parent_id': menu.parent_id.id or False,
                'page_url': menu.page_id.url or False,
                'page_id': menu.page_id.id or False,
                'new_window': menu.new_window,
                'is_mega_menu': menu.is_mega_menu,
                'mega_menu_content': menu.mega_menu_content or False,
                'mega_menu_classes': menu.mega_menu_classes or False,
                'translations': translations,
                'group_xmlids': self._group_xmlids(menu.group_ids),
            })
        return data

    # ------------------------------------------------------------------
    # Attachments
    # ------------------------------------------------------------------

    def _export_attachments(self, website, collected_ids, zf, log):
        Attachment = self.env['ir.attachment']
        # Biblioteca de mídia do site. Uploads do editor gravam
        # res_model='ir.ui.view' — a versão 1.0 excluía justamente esses.
        own = Attachment.search([
            ('website_id', '=', website.id),
            ('res_field', '=', False),
            '|', '|',
            ('mimetype', '=like', 'image/%'),
            ('url', '=like', '/_custom/%'),
            ('res_model', '=', 'ir.ui.view'),
        ])
        # Descarta o que veio de módulo/tema (tem xml_id) numa consulta só,
        # em vez de uma busca por anexo.
        module_ids = set(self.env['ir.model.data'].sudo().search_fetch([
            ('model', '=', 'ir.attachment'),
            ('res_id', 'in', own.ids),
        ], ['res_id']).mapped('res_id'))
        wanted = set(own.ids) - module_ids

        # Anexos citados no HTML entram sempre, se forem conteúdo web.
        for att in Attachment.browse(list(collected_ids)).exists():
            try:
                att.check_access('read')
            except AccessError:
                log.append(f"Anexo {att.id} citado no site sem permissão de leitura: ignorado.")
                continue
            if not att.public and att.res_model not in (False, 'ir.ui.view'):
                log.append(f"Anexo {att.id} ('{att.name}') é privado e ligado a "
                           f"{att.res_model}: não exportado.")
                continue
            wanted.add(att.id)

        attachments = Attachment.browse(list(wanted))
        # Leva o original das imagens recortadas/otimizadas pelo editor.
        if 'original_id' in Attachment._fields:
            originals = attachments.original_id
            attachments |= originals.filtered(
                lambda a: a.public or a.res_model in (False, 'ir.ui.view'))

        data = []
        for att in attachments.sorted('id'):
            filename = False
            if att.type == 'binary':
                raw = att.raw
                if raw:
                    filename = str(att.id)
                    zf.writestr(f'attachments/files/{filename}', raw)
            data.append({
                'id': att.id,
                'name': att.name,
                'type': att.type,
                'mimetype': att.mimetype,
                'url': att.url or False,
                'key': att.key or False,
                'public': att.public,
                'res_model': 'ir.ui.view' if att.res_model == 'ir.ui.view' else False,
                'original_id': att.original_id.id if 'original_id' in att._fields else False,
                'filename': filename,
                'description': att.description or False,
            })
        return data

    # ------------------------------------------------------------------
    # Assets
    # ------------------------------------------------------------------

    def _export_assets(self, website, attachment_ids):
        assets = self.env['ir.asset'].with_context(active_test=False).search([
            ('website_id', '=', website.id),
            ('path', '=like', '/_custom/%'),
        ])
        custom_atts = self.env['ir.attachment'].search([
            ('url', 'in', assets.mapped('path')),
            ('website_id', '=', website.id),
        ])
        attachment_ids.update(custom_atts.ids)
        return [{
            'id': asset.id,
            'name': asset.name,
            'key': asset.key or False,
            'bundle': asset.bundle,
            'directive': asset.directive,
            'path': asset.path,
            'target': asset.target or False,
            'active': asset.active,
            'sequence': asset.sequence,
        } for asset in assets]

    # ------------------------------------------------------------------
    # Snippet filters
    # ------------------------------------------------------------------

    def _export_snippet_filters(self, website, referenced_ids, log):
        SnippetFilter = self.env['website.snippet.filter']
        own = SnippetFilter.search([('website_id', '=', website.id)])
        data = []
        # Filtros padrão (sem site) citados nos snippets: só o xml_id. Id de
        # dado de módulo muda de uma base para outra; o xml_id não.
        for sf in SnippetFilter.browse(list(referenced_ids)).exists() - own:
            xmlid = xmlid_of(sf)
            if xmlid:
                data.append({'id': sf.id, 'reference_only': True, 'xmlid': xmlid})
            else:
                log.append(f"Snippet dinâmico usa o filtro {sf.id} ('{sf.name}'), "
                           f"sem xml_id e de outro site: a referência pode quebrar.")

        for sf in own:
            vals = {
                'id': sf.id,
                'name': sf.name,
                'translations': read_translations(sf, FILTER_TRANSLATED_FIELDS),
                'field_names': sf.field_names,
                'limit': sf.limit,
                'is_published': sf.is_published,
                'action_server_xmlid': xmlid_of(sf.action_server_id),
                'filter_xmlid': xmlid_of(sf.filter_id),
            }
            # ir.filters criado pelo usuário não tem xml_id: leva a definição.
            if sf.filter_id and not vals['filter_xmlid']:
                f = sf.filter_id
                vals['filter_def'] = {
                    'name': f.name, 'model_id': f.model_id, 'domain': f.domain,
                    'context': f.context, 'sort': f.sort,
                }
            if sf.action_server_id and not vals['action_server_xmlid']:
                log.append(f"Filtro '{sf.name}' usa ação de servidor sem xml_id: "
                           f"não será recriado no destino.")
            data.append(vals)
        return data

    # ------------------------------------------------------------------
    # Redirects
    # ------------------------------------------------------------------

    def _export_redirects(self, website):
        redirects = self.env['website.rewrite'].with_context(active_test=False).search([
            ('website_id', '=', website.id),
        ])
        return [{
            'id': rd.id,
            'name': rd.name,
            'url_from': rd.url_from,
            'url_to': rd.url_to,
            'route_path': rd.route_id.path or False,
            'redirect_type': rd.redirect_type,
            'active': rd.active,
            'sequence': rd.sequence,
        } for rd in redirects]

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _export_website_settings(self, website, log):
        plain = [
            'domain', 'homepage_url',
            'social_twitter', 'social_facebook', 'social_github', 'social_linkedin',
            'social_youtube', 'social_instagram', 'social_tiktok', 'social_discord',
            'google_analytics_key', 'google_search_console',
            'plausible_site', 'custom_code_head', 'custom_code_footer', 'robots_txt',
            'cdn_activated', 'cdn_url', 'cdn_filters', 'cookies_bar',
            'auto_redirect_lang', 'block_third_party_domains',
            'custom_blocked_third_party_domains',
        ]
        data = {'name': website.name}
        for fname in plain:
            if fname in website._fields:
                data[fname] = website[fname]

        if self.env.user.has_group('base.group_system'):
            for fname in SECRET_SETTINGS:
                data[fname] = website[fname] or False
        else:
            log.append("Chaves de API (Google Maps, Plausible) não exportadas: "
                       "exige administrador.")

        data['language_codes'] = website.language_ids.mapped('code')
        data['default_lang_code'] = website.default_lang_id.code or False

        for bin_field in ('logo', 'favicon', 'social_default_image'):
            value = website[bin_field]
            if value:
                data[bin_field] = value.decode('ascii') if isinstance(value, bytes) else value
        return data
