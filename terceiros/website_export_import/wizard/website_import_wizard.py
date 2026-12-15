import base64
import io
import json
import logging
import zipfile

from odoo import fields, models, release
from odoo.exceptions import UserError

from .common import (
    CONTENT_REF_PATTERN, FILTER_ID_PATTERN, IMAGE_REF_PATTERN,
    ORIGINAL_ID_PATTERN, write_translations,
)

_logger = logging.getLogger(__name__)

DEFAULT_MAX_UNZIPPED_MB = 2048


class WebsiteImportWizard(models.TransientModel):
    _name = 'website.import.wizard'
    _description = 'Website Import Wizard'

    import_file = fields.Binary('Import File')
    import_filename = fields.Char('Filename')
    website_name = fields.Char(
        'New Website Name',
        help="Name for the new website that will be created from the import.")
    company_id = fields.Many2one('res.company', string='Company',
                                 default=lambda self: self.env.company)
    apply_theme = fields.Boolean(
        'Aplicar o tema da origem', default=True,
        help="Se o tema usado na origem estiver instalado nesta base, carrega-o "
             "no novo site antes de importar. Sem isso, o clone herda o visual "
             "padrão do Odoo.")
    apply_domain = fields.Boolean(
        'Copiar o domínio', default=False,
        help="Grava no novo site o mesmo domínio da origem. Deixe desmarcado se "
             "a origem continuar no ar nesta mesma base.")
    keep_unmapped_ids = fields.Boolean(
        'Manter ids de imagens não exportadas', default=False,
        help="Marque só se o destino for uma restauração da base de origem "
             "(mesmos ids). Caso contrário, a referência passaria a apontar para "
             "outro arquivo qualquer; desmarcado, vira imagem vazia e entra no log.")

    state = fields.Selection([
        ('upload', 'Upload'),
        ('preview', 'Preview'),
        ('done', 'Done'),
    ], default='upload')

    preview_info = fields.Text('Preview Info', readonly=True)
    views_count = fields.Integer('Views', readonly=True)
    pages_count = fields.Integer('Pages', readonly=True)
    menus_count = fields.Integer('Menus', readonly=True)
    attachments_count = fields.Integer('Attachments', readonly=True)
    assets_count = fields.Integer('Assets', readonly=True)
    filters_count = fields.Integer('Snippet Filters', readonly=True)
    redirects_count = fields.Integer('Redirects', readonly=True)
    has_settings = fields.Boolean('Has Settings', readonly=True)

    created_website_id = fields.Many2one('website', string='Created Website', readonly=True)
    import_log = fields.Text('Import Log', readonly=True)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_preview(self):
        self.ensure_one()
        with self._open_zip() as zf:
            manifest = self._read_json(zf, 'manifest.json')
            if not manifest:
                raise UserError("Arquivo inválido: falta manifest.json.")

            theme = manifest.get('theme')
            theme_line = f"Tema: {theme or 'nenhum'}"
            if theme:
                mod = self.env['ir.module.module'].sudo().search([('name', '=', theme)], limit=1)
                if not mod or mod.state != 'installed':
                    theme_line += "  ⚠ NÃO instalado nesta base — o visual não será idêntico."
            info_lines = [
                f"Origem: {manifest.get('source_database', '?')}",
                f"Site: {manifest.get('source_website', '?')}",
                f"Exportado em: {manifest.get('export_date', '?')}",
                f"Odoo: {manifest.get('odoo_version', '?')} (esta base: {release.major_version})",
                f"Formato: {manifest.get('format_version', 1)}"
                f"{'' if manifest.get('full_clone') else '  ⚠ exportação parcial (sem clone completo)'}",
                theme_line,
            ]
            count = lambda p: len(self._read_json(zf, p) or [])  # noqa: E731
            self.write({
                'state': 'preview',
                'website_name': self.website_name or manifest.get('source_website') or 'Imported Website',
                'preview_info': '\n'.join(info_lines),
                'views_count': count('views/views.json'),
                'pages_count': count('pages/pages.json'),
                'menus_count': count('menus/menus.json'),
                'attachments_count': count('attachments/attachments.json'),
                'assets_count': count('assets/assets.json'),
                'filters_count': count('snippet_filters/snippet_filters.json'),
                'redirects_count': count('redirects/redirects.json'),
                'has_settings': 'website_settings.json' in zf.namelist(),
            })
        return self._reopen()

    def action_import(self):
        self.ensure_one()
        if not self.env.user.has_group('base.group_system'):
            # O ZIP carrega QWeb (executado no servidor) e código de <head>.
            raise UserError("A importação de site é restrita a administradores.")
        if not self.website_name:
            raise UserError("Informe o nome do novo site.")

        log = []
        with self._open_zip() as zf:
            manifest = self._read_json(zf, 'manifest.json') or {}
            src_version = manifest.get('odoo_version')
            if src_version and src_version != release.major_version:
                raise UserError(
                    f"O arquivo veio do Odoo {src_version} e esta base é "
                    f"{release.major_version}. Views de versões diferentes quebram o site.")

            settings = self._read_json(zf, 'website_settings.json') or {}
            website = self._create_new_website(settings, log)

            if self.apply_theme and manifest.get('theme'):
                self._apply_theme(website, manifest['theme'], log)

            filter_map = self._import_snippet_filters(
                self._read_json(zf, 'snippet_filters/snippet_filters.json') or [], website, log)
            att_map = self._import_attachments(
                self._read_json(zf, 'attachments/attachments.json') or [], zf, website, log)
            remap = lambda html: self._remap_refs(html, att_map, filter_map, log)  # noqa: E731

            view_map = self._import_views(
                self._read_json(zf, 'views/views.json') or [], remap, website, log)
            self._import_pages(
                self._read_json(zf, 'pages/pages.json') or [], view_map, remap, website, log)
            self._import_menus(
                self._read_json(zf, 'menus/menus.json') or [], remap, website, log)
            self._import_assets(
                self._read_json(zf, 'assets/assets.json') or [], website, log)
            self._import_redirects(
                self._read_json(zf, 'redirects/redirects.json') or [], website, log)
            if settings:
                self._apply_website_settings(settings, website, log)

        self.env.flush_all()
        self.env.registry.clear_cache('assets', 'templates', 'routing')
        log.append("Caches de assets, templates e rotas invalidados.")

        self.write({
            'state': 'done',
            'created_website_id': website.id,
            'import_log': '\n'.join(log),
        })
        return self._reopen()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _open_zip(self):
        if not self.import_file:
            raise UserError("Envie o arquivo ZIP.")
        try:
            zf = zipfile.ZipFile(io.BytesIO(base64.b64decode(self.import_file)), 'r')
        except (zipfile.BadZipFile, ValueError) as e:
            raise UserError(f"ZIP inválido: {e}") from e
        limit_mb = int(self.env['ir.config_parameter'].sudo().get_param(
            'website_export_import.max_unzipped_mb', DEFAULT_MAX_UNZIPPED_MB))
        total = sum(i.file_size for i in zf.infolist())
        if total > limit_mb * 1024 * 1024:
            zf.close()
            raise UserError(
                f"O ZIP descompactado ocupa {total // 1048576} MB, acima do limite de "
                f"{limit_mb} MB (parâmetro website_export_import.max_unzipped_mb).")
        return zf

    @staticmethod
    def _read_json(zf, path):
        try:
            return json.loads(zf.read(path))
        except KeyError:
            return None
        except json.JSONDecodeError as e:
            raise UserError(f"{path} está corrompido: {e}") from e

    def _safe(self, log, label, func):
        """Executa func num savepoint.

        No Odoo 19 o INSERT acontece antes das @api.constrains. Sem savepoint,
        um registro que falha na validação continua gravado na transação e é
        confirmado no fim — a versão 1.0 fazia exatamente isso.
        """
        try:
            with self.env.cr.savepoint():
                return func()
        except Exception as e:  # noqa: BLE001 — cada falha vira linha de log
            _logger.warning("Import de site: %s falhou: %s", label, e)
            log.append(f"  ERRO em {label}: {e}")
            return None

    def _remap_refs(self, html, att_map, filter_map, log):
        if not html:
            return html
        if isinstance(html, dict):
            return {lang: self._remap_refs(v, att_map, filter_map, log) for lang, v in html.items()}
        html = str(html)
        unresolved = set()

        def new_att_id(old):
            old = int(old)
            if old in att_map:
                return att_map[old]
            unresolved.add(old)
            return old if self.keep_unmapped_ids else 0

        for prefix, pattern in (('/web/image/', IMAGE_REF_PATTERN),
                                ('/web/content/', CONTENT_REF_PATTERN)):
            html = pattern.sub(lambda m, p=prefix: f"{p}{new_att_id(m.group(1))}", html)
        html = ORIGINAL_ID_PATTERN.sub(
            lambda m: f"{m.group(1)}{new_att_id(m.group(2))}{m.group(3)}", html)

        def filter_sub(m):
            old = int(m.group(2))
            if old not in filter_map:
                log.append(f"  Aviso: snippet dinâmico cita o filtro {old}, não importado.")
                return m.group(0)
            return f"{m.group(1)}{filter_map[old]}{m.group(3)}"
        html = FILTER_ID_PATTERN.sub(filter_sub, html)

        if unresolved:
            log.append(f"  Aviso: anexos citados e ausentes no ZIP: {sorted(unresolved)}")
        return html

    def _resolve_groups(self, group_xmlids, log, label):
        groups = self.env['res.groups']
        for xmlid in group_xmlids or []:
            group = self.env.ref(xmlid, raise_if_not_found=False)
            if group and group._name == 'res.groups':
                groups |= group
            else:
                log.append(f"  Aviso: grupo {xmlid} não existe aqui ({label}); "
                           f"a restrição de acesso foi perdida.")
        return groups

    # ------------------------------------------------------------------
    # Website & theme
    # ------------------------------------------------------------------

    def _create_new_website(self, settings, log):
        vals = {'name': self.website_name, 'company_id': self.company_id.id}
        Lang = self.env['res.lang'].with_context(active_test=False)
        codes = settings.get('language_codes') or []
        langs = Lang.search([('code', 'in', codes), ('active', '=', True)])
        missing = set(codes) - set(langs.mapped('code'))
        if missing:
            log.append(f"Aviso: idiomas da origem inativos aqui: {sorted(missing)}. "
                       f"Ative-os e reimporte para manter as traduções visíveis.")
        default = langs.filtered(lambda lg: lg.code == settings.get('default_lang_code'))
        if langs:
            vals['language_ids'] = [(6, 0, langs.ids)]
        if default:
            vals['default_lang_id'] = default.id
        # website.create() chama _bootstrap_homepage(): cria menu raiz e a
        # view/página '/' específicas do novo site.
        website = self.env['website'].create(vals)
        log.append(f"Site criado: '{website.name}' (id={website.id})")
        return website

    def _apply_theme(self, website, theme_name, log):
        theme = self.env['ir.module.module'].sudo().search([('name', '=', theme_name)], limit=1)
        if not theme or theme.state != 'installed':
            log.append(f"Aviso: tema {theme_name} não está instalado nesta base. Instale-o "
                       f"e reimporte; sem ele o visual não será idêntico.")
            return

        def load():
            website.theme_id = theme
            for mod in theme._theme_get_stream_themes().filtered(lambda m: m.state == 'installed'):
                mod._theme_load(website)
            self.env['theme.utils'].with_context(website_id=website.id)._post_copy(theme)
            log.append(f"Tema {theme_name} carregado no novo site.")
        self._safe(log, f"carga do tema {theme_name}", load)

    # ------------------------------------------------------------------
    # Snippet filters (antes das views: o HTML cita os ids)
    # ------------------------------------------------------------------

    def _import_snippet_filters(self, data, website, log):
        SnippetFilter = self.env['website.snippet.filter']
        id_map = {}
        created = 0
        for sf in data:
            if sf.get('reference_only'):
                rec = self.env.ref(sf['xmlid'], raise_if_not_found=False)
                if rec:
                    id_map[sf['id']] = rec.id
                else:
                    log.append(f"  Aviso: filtro padrão {sf['xmlid']} não existe aqui.")
                continue

            def create_one(sf=sf):
                vals = {
                    'name': sf['name'],
                    'field_names': sf.get('field_names') or '',
                    'limit': sf.get('limit') or 16,
                    'is_published': sf.get('is_published', False),
                    'website_id': website.id,
                }
                if sf.get('action_server_xmlid'):
                    action = self.env.ref(sf['action_server_xmlid'], raise_if_not_found=False)
                    if action:
                        vals['action_server_id'] = action.id
                if sf.get('filter_xmlid'):
                    flt = self.env.ref(sf['filter_xmlid'], raise_if_not_found=False)
                    if flt:
                        vals['filter_id'] = flt.id
                elif sf.get('filter_def'):
                    vals['filter_id'] = self.env['ir.filters'].create(dict(sf['filter_def'])).id
                if not (vals.get('action_server_id') or vals.get('filter_id')):
                    raise UserError("fonte de dados (ação ou filtro) não encontrada nesta base")
                rec = SnippetFilter.create(vals)
                write_translations(rec, sf.get('translations'))
                return rec

            rec = self._safe(log, f"filtro de snippet '{sf.get('name')}'", create_one)
            if rec:
                id_map[sf['id']] = rec.id
                created += 1
        log.append(f"Filtros de snippet: {created} criados, {len(id_map) - created} mapeados")
        return id_map

    # ------------------------------------------------------------------
    # Attachments
    # ------------------------------------------------------------------

    def _import_attachments(self, data, zf, website, log):
        Attachment = self.env['ir.attachment']
        id_map = {}
        created = updated = 0
        for att in data:
            def import_one(att=att):
                vals = {
                    'name': att['name'],
                    'type': att.get('type') or 'binary',
                    'public': att.get('public', True),
                    'website_id': website.id,
                    'res_model': att.get('res_model') or False,
                    'res_id': False,
                }
                for key in ('mimetype', 'description', 'key', 'url'):
                    if att.get(key):
                        vals[key] = att[key]
                if vals['type'] == 'binary':
                    if not att.get('filename'):
                        raise UserError("arquivo binário ausente no ZIP")
                    vals['raw'] = zf.read(f"attachments/files/{att['filename']}")
                elif not att.get('url'):
                    raise UserError("anexo do tipo URL sem url")

                # SCSS/JS customizado: o tema pode já ter criado o mesmo
                # arquivo para este site. Atualiza em vez de duplicar.
                existing = Attachment
                if (att.get('url') or '').startswith('/_custom/'):
                    existing = Attachment.search([
                        ('url', '=', att['url']), ('website_id', '=', website.id),
                    ], limit=1)
                if existing:
                    existing.write({k: v for k, v in vals.items() if k in ('raw', 'mimetype', 'name')})
                    return existing, False
                return Attachment.create(vals), True

            res = self._safe(log, f"anexo {att.get('id')} '{att.get('name')}'", import_one)
            if res:
                rec, is_new = res
                id_map[att['id']] = rec.id
                created += is_new
                updated += not is_new

        # Segunda passada: vínculo com o original das imagens otimizadas.
        if 'original_id' in Attachment._fields:
            for att in data:
                old_orig = att.get('original_id')
                if old_orig and att['id'] in id_map and old_orig in id_map:
                    Attachment.browse(id_map[att['id']]).original_id = id_map[old_orig]

        log.append(f"Anexos: {created} criados, {updated} atualizados, "
                   f"{len(data) - created - updated} com erro")
        return id_map

    # ------------------------------------------------------------------
    # Views
    # ------------------------------------------------------------------

    @staticmethod
    def _sort_views(data):
        """Ordena para que toda view venha depois da view-pai do mesmo lote.

        A 1.0 separava só "sem pai" / "com pai"; numa cadeia A <- B <- C, C
        podia ser criada antes de B e acabava pendurada na view genérica.
        """
        by_key = {}
        for v in data:
            if v.get('key'):
                by_key.setdefault(v['key'], v)
        ordered, state = [], {}

        def visit(v):
            ident = id(v)
            if state.get(ident) == 'done':
                return
            if state.get(ident) == 'visiting':  # ciclo: não deveria existir
                return
            state[ident] = 'visiting'
            parent = by_key.get(v.get('inherit_id_key'))
            if parent is not None and parent is not v:
                visit(parent)
            state[ident] = 'done'
            ordered.append(v)

        for v in data:
            visit(v)
        return ordered

    def _find_parent(self, key, website, key_map):
        if key in key_map:
            return key_map[key]
        # Específica do site de destino primeiro (NULLs por último em ASC),
        # depois a genérica. Nunca a cópia de OUTRO site — a 1.0 fazia
        # search([('key','=',k)], limit=1) e podia pegar qualquer uma.
        return self.env['ir.ui.view'].with_context(active_test=False).search([
            ('key', '=', key),
            ('website_id', 'in', (False, website.id)),
        ], order='website_id', limit=1)

    def _import_views(self, data, remap, website, log):
        View = self.env['ir.ui.view'].with_context(active_test=False)
        key_map = {}
        id_map = {}
        created = updated = skipped = 0
        pending_translations = []

        for vd in self._sort_views(data):
            label = f"view '{vd.get('key') or vd.get('name')}'"
            inherit_key = vd.get('inherit_id_key')
            parent = self._find_parent(inherit_key, website, key_map) if inherit_key else View
            if inherit_key and not parent:
                log.append(f"  Ignorada {label}: view-pai {inherit_key} não existe "
                           f"(módulo não instalado?).")
                skipped += 1
                continue

            def import_one(vd=vd, parent=parent, label=label):
                vals = {
                    'name': vd['name'],
                    'type': 'qweb',
                    'arch_db': remap(vd.get('arch_db') or ''),
                    'mode': vd.get('mode') or ('extension' if parent else 'primary'),
                    'active': vd.get('active', True),
                    'priority': vd.get('priority', 16),
                    'website_id': website.id,
                    'visibility': vd.get('visibility') or False,
                    'track': vd.get('track', False),
                    'inherit_id': parent.id or False,
                    # 1.0 gravava 'groups_id', que não existe no Odoo 19:
                    # toda view com grupo falhava e a página sumia.
                    'group_ids': [(6, 0, self._resolve_groups(
                        vd.get('group_xmlids'), log, label).ids)],
                }
                if 'arch_updated' in vd:
                    vals['arch_updated'] = vd['arch_updated']
                existing = View
                if vd.get('key'):
                    vals['key'] = vd['key']
                    # Upsert: a homepage do bootstrap e as cópias do tema já
                    # existem com a mesma chave. Criar outra gera duas views
                    # com a mesma chave no mesmo site.
                    existing = View.search([
                        ('key', '=', vd['key']), ('website_id', '=', website.id),
                    ], limit=1)
                if existing:
                    existing.with_context(no_cow=True).write(vals)
                    rec, is_new = existing, False
                else:
                    rec, is_new = View.with_context(no_cow=True).create(vals), True
                if vd.get('visibility_password'):
                    rec.sudo().visibility_password = vd['visibility_password']
                elif vd.get('visibility') == 'password':
                    log.append(f"  Aviso: {label} é protegida por senha e veio sem "
                               f"senha; defina uma nova.")
                return rec, is_new

            res = self._safe(log, label, import_one)
            if not res:
                skipped += 1
                continue
            rec, is_new = res
            created += is_new
            updated += not is_new
            id_map[vd['id']] = rec
            if vd.get('key'):
                key_map[vd['key']] = rec
            if vd.get('translations'):
                trans = dict(vd['translations'])
                if trans.get('arch_db'):
                    trans['arch_db'] = remap(trans['arch_db'])
                pending_translations.append((rec, trans))

        # Traduções por último: write() no idioma do usuário sobrescreveria.
        for rec, trans in pending_translations:
            self._safe(log, f"traduções de {rec.key}", lambda r=rec, t=trans: write_translations(r, t))

        self._repoint_children(key_map, website, log)
        log.append(f"Views: {created} criadas, {updated} atualizadas, {skipped} ignoradas/erro")
        return id_map

    def _repoint_children(self, key_map, website, log):
        """Reproduz o copy-on-write: filhas deste site que ainda herdam da view
        genérica passam a herdar da cópia específica importada."""
        View = self.env['ir.ui.view'].with_context(active_test=False)
        moved = 0
        for key, specific in key_map.items():
            generic = View.search([('key', '=', key), ('website_id', '=', False)])
            if not generic:
                continue
            children = View.search([
                ('inherit_id', 'in', generic.ids),
                ('website_id', '=', website.id),
            ])
            if children:
                self._safe(log, f"reparent de filhas de {key}",
                           lambda c=children, s=specific: c.with_context(no_cow=True).write(
                               {'inherit_id': s.id}))
                moved += len(children)
        if moved:
            log.append(f"  {moved} views reapontadas para cópias específicas do site")

    # ------------------------------------------------------------------
    # Pages
    # ------------------------------------------------------------------

    def _import_pages(self, data, view_map, remap, website, log):
        Page = self.env['website.page'].with_context(active_test=False)
        created = updated = skipped = 0
        for pd in data:
            url = pd.get('url')
            view = view_map.get(pd.get('view_id'))
            if not view and pd.get('view_id_key'):
                view = self.env['ir.ui.view'].with_context(active_test=False).search([
                    ('key', '=', pd['view_id_key']), ('website_id', '=', website.id),
                ], limit=1)
            if not view:
                log.append(f"  Página '{url}' ignorada: view não importada.")
                skipped += 1
                continue

            def import_one(pd=pd, view=view, url=url):
                vals = {
                    'url': url,
                    'view_id': view.id,
                    'is_published': pd.get('is_published', False),
                    'website_indexed': pd.get('website_indexed', True),
                    'is_new_page_template': pd.get('is_new_page_template', False),
                    'date_publish': pd.get('date_publish') or False,
                    'header_overlay': pd.get('header_overlay', False),
                    'header_color': pd.get('header_color') or False,
                    'header_text_color': pd.get('header_text_color') or False,
                    'header_visible': pd.get('header_visible', True),
                    'footer_visible': pd.get('footer_visible', True),
                }
                if pd.get('website_meta_og_img'):
                    vals['website_meta_og_img'] = remap(pd['website_meta_og_img'])
                existing = Page.search([('url', '=', url), ('website_id', '=', website.id)], limit=1)
                if existing:
                    old_view = existing.view_id
                    existing.write(vals)
                    self._drop_orphan_view(old_view, view, log)
                    return False
                Page.create(vals)
                return True

            res = self._safe(log, f"página '{url}'", import_one)
            if res is None:
                skipped += 1
            elif res:
                created += 1
            else:
                updated += 1
        log.append(f"Páginas: {created} criadas, {updated} atualizadas, {skipped} ignoradas/erro")
        extra = set(Page.search([('website_id', '=', website.id)]).mapped('url')) - {
            p.get('url') for p in data}
        if extra:
            log.append(f"  Aviso: páginas no destino que não existem na origem "
                       f"(vindas do tema?): {sorted(extra)}")

    def _drop_orphan_view(self, old_view, new_view, log):
        """A página '/' do bootstrap trocou de view: remove a antiga se
        ficou órfã, para não restar view duplicada/solta no site."""
        if not old_view or old_view == new_view or not old_view.website_id:
            return
        if old_view.page_ids or old_view.inherit_children_ids:
            return
        key = old_view.key
        old_view.unlink()
        log.append(f"  View órfã do bootstrap removida ({key})")

    # ------------------------------------------------------------------
    # Menus
    # ------------------------------------------------------------------

    def _import_menus(self, data, remap, website, log):
        Menu = self.env['website.menu']
        root = Menu.search([('website_id', '=', website.id), ('parent_id', '=', False)], limit=1)
        if root:
            # Remove Home do bootstrap e menus do tema; a árvore vem do ZIP.
            Menu.search([('website_id', '=', website.id), ('parent_id', '=', root.id)]).unlink()

        old_to_new = {m['id']: root for m in data if not m.get('parent_id')}
        remaining = [m for m in data if m.get('parent_id')]
        created = 0
        while remaining:
            progressed = False
            next_round = []
            for md in remaining:
                parent = old_to_new.get(md['parent_id'])
                if parent is None:
                    next_round.append(md)
                    continue
                progressed = True

                def create_one(md=md, parent=parent):
                    page = Menu.env['website.page']
                    if md.get('page_url'):
                        page = page.search([
                            ('url', '=', md['page_url']), ('website_id', '=', website.id),
                        ], limit=1)
                    vals = {
                        'name': md['name'],
                        'url': md.get('url') or '#',
                        'sequence': md.get('sequence', 10),
                        'parent_id': parent.id or False,
                        'website_id': website.id,
                        'new_window': md.get('new_window', False),
                        'mega_menu_classes': md.get('mega_menu_classes') or False,
                        'group_ids': [(6, 0, self._resolve_groups(
                            md.get('group_xmlids'), log, f"menu '{md['name']}'").ids)],
                    }
                    if page:
                        vals['page_id'] = page.id
                    if md.get('mega_menu_content'):
                        vals['mega_menu_content'] = remap(md['mega_menu_content'])
                        vals['is_mega_menu'] = True
                    rec = Menu.create(vals)
                    trans = dict(md.get('translations') or {})
                    if trans.get('mega_menu_content'):
                        trans['mega_menu_content'] = remap(trans['mega_menu_content'])
                    write_translations(rec, trans)
                    return rec

                rec = self._safe(log, f"menu '{md.get('name')}'", create_one)
                if rec:
                    old_to_new[md['id']] = rec
                    created += 1
                else:
                    # Falhou: os filhos não têm onde pendurar.
                    old_to_new[md['id']] = None
            remaining = [m for m in next_round if old_to_new.get(m['parent_id'], 0) is not None]
            dropped = len(next_round) - len(remaining)
            if dropped:
                log.append(f"  {dropped} submenus descartados: o menu-pai falhou.")
            if not progressed:
                break
        if remaining:
            log.append(f"  Aviso: {len(remaining)} menus sem pai resolvido.")
        log.append(f"Menus: {created} criados")

    # ------------------------------------------------------------------
    # Assets
    # ------------------------------------------------------------------

    def _import_assets(self, data, website, log):
        Asset = self.env['ir.asset'].with_context(active_test=False)
        Attachment = self.env['ir.attachment']
        created = updated = skipped = 0
        for ad in data:
            path = ad['path']
            if path.startswith('/_custom/') and not Attachment.search_count([
                ('url', '=', path), ('website_id', '=', website.id),
            ], limit=1):
                log.append(f"  Asset '{ad.get('name')}' ignorado: arquivo {path} não importado.")
                skipped += 1
                continue

            def import_one(ad=ad, path=path):
                vals = {
                    'name': ad['name'],
                    'bundle': ad['bundle'],
                    'directive': ad.get('directive') or 'append',
                    'path': path,
                    'active': ad.get('active', True),
                    'sequence': ad.get('sequence', 16),
                    'website_id': website.id,
                    'target': ad.get('target') or False,
                }
                if ad.get('key'):
                    vals['key'] = ad['key']
                existing = Asset.search([('path', '=', path), ('website_id', '=', website.id)], limit=1)
                if existing:
                    existing.write(vals)
                    return False
                Asset.create(vals)
                return True

            res = self._safe(log, f"asset '{ad.get('name')}'", import_one)
            if res is None:
                skipped += 1
            elif res:
                created += 1
            else:
                updated += 1
        log.append(f"Assets: {created} criados, {updated} atualizados, {skipped} ignorados/erro")

    # ------------------------------------------------------------------
    # Redirects
    # ------------------------------------------------------------------

    def _import_redirects(self, data, website, log):
        Rewrite = self.env['website.rewrite']
        created = 0
        for rd in data:
            def create_one(rd=rd):
                vals = {
                    'name': rd['name'],
                    'url_from': rd.get('url_from'),
                    'url_to': rd.get('url_to') or False,
                    'redirect_type': rd.get('redirect_type') or '301',
                    'active': rd.get('active', True),
                    'sequence': rd.get('sequence') or 0,
                    'website_id': website.id,
                }
                if rd.get('route_path'):
                    route = self.env['website.route'].search([('path', '=', rd['route_path'])], limit=1)
                    if route:
                        vals['route_id'] = route.id
                return Rewrite.create(vals)

            if self._safe(log, f"redirecionamento '{rd.get('name')}'", create_one):
                created += 1
        log.append(f"Redirecionamentos: {created} de {len(data)}")

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _apply_website_settings(self, data, website, log):
        fields_list = [
            'social_twitter', 'social_facebook', 'social_github', 'social_linkedin',
            'social_youtube', 'social_instagram', 'social_tiktok', 'social_discord',
            'google_analytics_key', 'google_search_console', 'google_maps_api_key',
            'plausible_shared_key', 'plausible_site',
            'custom_code_head', 'custom_code_footer', 'robots_txt',
            'cdn_activated', 'cdn_url', 'cdn_filters',
            'cookies_bar', 'auto_redirect_lang', 'homepage_url',
            'block_third_party_domains', 'custom_blocked_third_party_domains',
            'logo', 'favicon', 'social_default_image',
        ]
        if self.apply_domain:
            fields_list.append('domain')
        elif data.get('domain'):
            log.append(f"Domínio da origem ({data['domain']}) não copiado — "
                       f"configure o do novo site.")
        vals = {f: data[f] for f in fields_list if f in data and f in website._fields}
        if vals:
            self._safe(log, "configurações do site", lambda: website.write(vals))
            log.append(f"Configurações do site: {len(vals)} campos")
