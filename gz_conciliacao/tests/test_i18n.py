# -*- coding: utf-8 -*-
"""T22 — pt_BR translation of gz_conciliacao and its bridges (decisao_admin §6 item 10).

* the .pot generated NOW by Odoo's own exporter (Python ``_()``/``env._()``, XML views,
  QWeb, JS ``_t``, fields, selections, help) is fully covered by ``i18n/pt_BR.po``,
  with the same placeholders (``%(x)s``, ``%s``, ``{}``) on both sides;
* the shipped ``i18n/gz_conciliacao.pot`` is the current one;
* no source pattern hides strings from the exporter (``t = env._`` aliases, a
  ``(`` right after a ``_()`` call read as another call) — both left English
  text on the screen before T22;
* the engine's fixed block texts reach the screen translated;
* forced errors (locked period, line already reconciled, company not selected)
  come in Portuguese with the next action (rubric §6 item 10).
"""
import io
import re
from pathlib import Path

import polib

from odoo.exceptions import AccessError, UserError
from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged
from odoo.tools.translate import trans_export

from odoo.addons.gz_conciliacao.services import apresentacao

from .test_aplicador import AplicadorCommon

MODULO = 'gz_conciliacao'
PONTES = ('gz_conciliacao_financeiro_br', 'gz_conciliacao_mcp', 'gz_conciliacao_kit')
#: Placeholders that must survive the translation untouched.
RE_PH = re.compile(r'%\([A-Za-z_]+\)[sdf]|%[sdf]|\{[A-Za-z_0-9]*\}')
#: A msgid that is a bare code identifier (``cnpj_igual``, ``journal_id``) was extracted
#: by mistake: a "(" right after a ``_()`` call is read as another translatable call.
RE_IDENTIFICADOR = re.compile(r'[a-z0-9]+(_[a-z0-9]+)+')
#: ``t = env._`` / ``t = self.env._``: calls through the alias never reach the .pot.
RE_ALIAS = re.compile(r'^\s*(?!_\s*=)\w+\s*=\s*(self\.)?env\._\s*$', re.M)


def _placeholders(texto):
    return sorted(RE_PH.findall(texto))


def _norm(texto):
    return re.sub(r'\s+', ' ', texto).strip()


#: ``#: model:ir.model.fields...:<module>.<xmlid>`` occurrences of field strings/help/selections.
RE_OCORRENCIA_CAMPO = re.compile(r'^model:ir\.model\.fields(\.selection)?,[a-z_]+:(?P<xmlid>\S+)$')


@tagged('post_install', '-at_install')
class TestI18nArquivos(TransactionCase):

    def _pot_atual(self):
        """The .pot of the module as Odoo exports it NOW, without the terms of fields that
        other installed modules add to our models (audit B-1).

        Example: with ``rating`` installed, ``mail.thread`` gets ``rating_ids`` ("Ratings")
        and every model of this module inheriting it carries that field — exported under
        ``module: gz_conciliacao`` although no line of this module declares it. A term is
        kept when at least one of its occurrences is not a field, or is a field (or a
        selection value of a field) that this module itself defines or extends.
        """
        buffer = io.BytesIO()
        trans_export(None, [MODULO], buffer, 'po', self.env)
        return self._filtrar(polib.pofile(buffer.getvalue().decode()))

    def _filtrar(self, pot):
        for entrada in [e for e in pot if not self._termo_do_modulo(e)]:
            pot.remove(entrada)
        return pot

    def _termo_do_modulo(self, entrada):
        for ocorrencia, _linha in entrada.occurrences or [('', '')]:
            casou = RE_OCORRENCIA_CAMPO.match(ocorrencia or '')
            if not casou:
                return True
            registro = self.env.ref(casou['xmlid'], raise_if_not_found=False)
            if registro is None:
                return True
            campo_ir = registro.field_id if registro._name == 'ir.model.fields.selection' \
                else registro
            campo = self.env[campo_ir.model]._fields.get(campo_ir.name) \
                if campo_ir.model in self.env else None
            if campo is None or MODULO in (campo._modules or ()):
                return True
        return False

    def test_filtro_ignora_campos_herdados_de_outros_modulos(self):
        """B-1: the filter keeps the module's own field terms and drops inherited ones."""
        def entrada(xmlid):
            return polib.POEntry(msgid='x', occurrences=[(
                'model:ir.model.fields,field_description:%s' % xmlid, '')])
        proprio = entrada('gz_conciliacao.field_gzc_decisao__canal')
        self.assertTrue(self._termo_do_modulo(proprio))
        herdado = self.env['ir.model.data'].search([
            ('module', '=', MODULO), ('model', '=', 'ir.model.fields'),
            ('name', '=', 'field_gzc_decisao__message_ids')], limit=1)
        self.assertTrue(herdado, "mail.thread field reflected under the module")
        self.assertFalse(self._termo_do_modulo(entrada('%s.%s' % (MODULO, herdado.name))))
        texto = polib.POEntry(msgid='y', occurrences=[('code:addons/gz_conciliacao/x.py', '1')])
        self.assertTrue(self._termo_do_modulo(texto))

    def _po(self, modulo, nome='pt_BR.po'):
        caminho = Path(get_module_path(modulo)) / 'i18n' / nome
        self.assertTrue(caminho.is_file(), "%s is missing" % caminho)
        return polib.pofile(str(caminho))

    def test_po_cobre_todo_o_pot_gerado_agora(self):
        pot = self._pot_atual()
        self.assertGreater(len(pot), 500, "the exporter found the module strings")
        po = {_norm(e.msgid): e.msgstr for e in self._po(MODULO) if not e.obsolete}
        sem_traducao = [e.msgid for e in pot if not po.get(_norm(e.msgid), '').strip()]
        self.assertFalse(sem_traducao, "msgids without pt_BR translation: %s" % sem_traducao[:20])

    def test_pot_do_modulo_esta_atualizado(self):
        # Both sides without the terms of fields inherited from other modules: the shipped
        # .pot/.po keep them (they translate the labels of those fields on our models), but
        # whether they are exported depends on which other modules are installed (B-1).
        atual = {_norm(e.msgid) for e in self._pot_atual()}
        arquivo = {_norm(e.msgid) for e in self._filtrar(self._po(MODULO, MODULO + '.pot'))}
        self.assertEqual(sorted(atual - arquivo), [], "i18n/gz_conciliacao.pot is outdated")
        self.assertEqual(sorted(arquivo - atual), [], "i18n/gz_conciliacao.pot has dead msgids")

    def test_placeholders_iguais(self):
        for modulo in (MODULO,) + PONTES:
            if not get_module_path(modulo):
                continue
            for entrada in self._po(modulo):
                self.assertTrue(entrada.msgstr.strip(), "%s: %r untranslated" % (modulo, entrada.msgid))
                self.assertEqual(_placeholders(entrada.msgid), _placeholders(entrada.msgstr),
                                 "%s: placeholders differ in %r" % (modulo, entrada.msgid))

    def test_print_report_name_continua_expressao_python(self):
        for entrada in self._po(MODULO):
            if entrada.msgid.startswith("'") and '% (object.' in entrada.msgid:
                compile(entrada.msgstr, '<report_name>', 'eval')

    def test_nenhum_identificador_extraido_por_engano(self):
        falsos = [e.msgid for e in self._pot_atual() if RE_IDENTIFICADOR.fullmatch(e.msgid)]
        self.assertEqual(falsos, [])

    def test_sem_alias_que_esconde_textos_do_exportador(self):
        raiz = Path(get_module_path(MODULO))
        achados = []
        for arquivo in sorted(raiz.rglob('*.py')):
            if 'tests' in arquivo.parts:
                continue
            for m in RE_ALIAS.finditer(arquivo.read_text(encoding='utf-8')):
                achados.append('%s: %s' % (arquivo.relative_to(raiz), m.group(0).strip()))
        self.assertEqual(achados, [])

    def test_bloqueios_do_motor_chegam_traduzidos(self):
        self.env['res.lang']._activate_lang('pt_BR')
        env_pt = self.env(context=dict(self.env.context, lang='pt_BR'))
        textos = ["Involves another company", "Partner not identified",
                  "Circuit breaker on: green precision below the target", "Already reconciled",
                  "Foreign currency: manual posting only",
                  "Locked period: ask a Manager to move the lock date",
                  "Too many combinations: use Match to pick the items",
                  "large batch: too many open items in the window, use filters",
                  "Above the Ready limit of R$ 5.000,00", "Postponed until 10/10/2026",
                  "The item 30 is reserved for the transaction of 25/09",
                  "The other end is reserved for the transaction of 25/09",
                  "The item 30 is reserved for another transaction",
                  "The other end is reserved for another transaction"]
        traduzidos = apresentacao.bloqueios(env_pt, textos)
        self.assertEqual(len(traduzidos), len(textos))
        for original, traduzido in zip(textos, traduzidos):
            self.assertNotEqual(original, traduzido, "engine text shown in English: %r" % original)
        self.assertIn("reservado para a linha de 25/09", traduzidos[10])
        rotulos = apresentacao._rotulos(env_pt)
        self.assertEqual(rotulos['valor_exato', False], "valor exato")


@tagged('post_install', '-at_install')
class TestI18nErrosEmPortugues(AplicadorCommon):
    """Forced errors of §6 item 10, in pt_BR, each with the next action."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['res.lang']._activate_lang('pt_BR')

    def setUp(self):
        super().setUp()
        self.env_pt = self.env(context=dict(self.env.context, lang='pt_BR'))

    def test_periodo_bloqueado(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0, data='2026-09-10')
        self.bloquear(self.empresas['A'], '2026-09-30')
        with self.assertRaisesRegex(UserError, r'período bloqueado.*Peça ao Gestor'):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids}, env=self.env_pt)

    def test_linha_ja_conciliada(self):
        titulo = self.titulo(100.0)
        linha = self.criar_linha(valor=100.0)
        self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids})
        with self.assertRaisesRegex(UserError, r'já foi conciliada por .*Recarregue a fila'):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': titulo.ids}, env=self.env_pt)

    def test_empresa_nao_marcada(self):
        linha = self.criar_linha('B', valor=10.0)
        env_a = self.env_pt['res.company'].with_context(
            allowed_company_ids=self.empresas['A'].ids).env
        with self.assertRaisesRegex(AccessError, r'não está marcada no seletor de empresas.*Marque-a'):
            self.aplicar(linha, {'acao': 'casar', 'aml_ids': [1]}, env=env_a)
