# -*- coding: utf-8 -*-
"""Obra 2811 "simplificar sem perder", segunda leva, frente D3 (o balcão).

* F4.1 (ENG-7, PRD-8) — nas Definições › Contratos, o bloco do balcão mostra fora do modo
  desenvolvedor só a "Assinatura eletrônica nos termos de exclusão e cancelamento" (a decisão do
  dono, com data). A chave mestra "Gestão de Contratos ligada" (ligada nas cinco) e o "Fechar a
  sessão sem uso" (o padrão, 120, nas cinco) vão para o modo desenvolvedor; o campo continua na
  tela (invisível) e o valor gravado vale;
* F4.2 (ODO-5) — das oito dicas, só a do "Para conferir" é da unidade (as cinco a escreveram); as
  outras sete viraram constante da suíte: o texto gravado é ignorado e o campo fica, só leitura;
* F4.3 (ENG-8) — as duas chaves dormentes do balcão (saída eletrônica e D8) têm data de decisão,
  28/12/2026; passada a data com a chave desligada, a guarda fica vermelha;
* F5.4 (UX-5) — o glossário também no backend do balcão: sem "autoatendimento" (é "pedidos do
  site") nem o "Aprovar parado" (parado é "sem andar há N dias"; o da UC é "travado");
* F5.5 (OPS-5) — as listas do backend do balcão explicam a lista vazia (o seletor de empresas).

Vermelho contra o s_int (a0d3e60): três campos à mostra, a dica gravada valendo em todas as abas,
sem as datas, os textos com "autoatendimento" e "Aprovar parado", as ações sem a dica do seletor.

Rodar: --test-tags gz_s_d3
"""
from lxml import etree

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

MODULO = "gz_portal_recepcao"
VISTA = "gz_portal_recepcao.res_config_settings_view_form_gz_recepcao"
#: o que o dono decide e por isso fica à mostra fora do modo desenvolvedor (F4.1)
A_MOSTRA = {"gz_rc_saida_eletronica"}
DICAS_CONSTANTES = ("esperando", "ligar", "resolvidos", "conferencia", "relatorio", "contrato",
                    "auditoria")
#: o glossário no backend do balcão (UX-5): o nome antigo, como está escrito
PROIBIDOS_BACKEND = ("autoatendimento", "Autoatendimento", "Registros para o gestor",
                     "Aprovar parado")
#: citações do rótulo de OUTRO módulo (o "Termo parado há (dias)" do gz_clinica_adesao), que o
#: balcão repete como está: mudam lá, não aqui. A ajuda dos roteiros também não pode mudar por
#: aqui: ela cita as tags (<b>, <ul>/<li>) e o casamento de traduções do Odoo 19
#: (`xml_term_adapter`) derruba o -u ao trocar esse texto.
CITACOES = ('"Termo parado há (dias)" do autoatendimento',)
DICA_SELETOR = "Vazio? Confira as empresas marcadas no canto superior"
ACOES_LISTA = ("gz_portal_recepcao.action_gz_recepcao_log",
               "gz_portal_recepcao.action_gz_recepcao_desistencia",
               "gz_portal_recepcao.action_gz_rc_papeis")


def _textos(arvore):
    """Os textos que a pessoa lê num arch (sem comentários nem atributos técnicos)."""
    for no in arvore.iter(etree.Element):
        for texto in (no.text, no.tail):
            if texto and texto.strip():
                yield texto
        for atributo in ("string", "help", "placeholder", "title", "confirm"):
            if no.get(atributo):
                yield no.get(atributo)


@tagged("post_install", "-at_install", "gz_s_d3")
class TestS2811D3Definicoes(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Settings = cls.env["res.config.settings"]
        cls.admin = cls.env.ref("base.user_admin")
        cls.unidade = cls.env["res.company"].create({"name": "Unidade D3 2811"})

    def _campos_do_balcao(self, arch):
        nomes = set()
        for no in arch.iter("field"):
            campo = self.Settings._fields.get(no.get("name"))
            if not campo or (campo._modules[0] if campo._modules else campo._module) != MODULO:
                continue
            escondido, anc = False, no
            while anc is not None:
                if anc.get("invisible") in ("1", "True", "true"):
                    escondido = True
                anc = anc.getparent()
            if not escondido:
                nomes.add(no.get("name"))
        return nomes

    # ── F4.1 ───────────────────────────────────────────────────────────
    def test_f41_so_a_decisao_do_dono_a_mostra(self):
        vista = self.env.ref("base.res_config_settings_view_form")
        arch = etree.fromstring(self.Settings.with_user(self.admin).get_view(
            vista.id, "form")["arch"])
        self.assertEqual(self._campos_do_balcao(arch), A_MOSTRA)
        # o escondido continua na tela (invisível) e valendo
        no_cliente = {no.get("name") for no in arch.iter("field")}
        for nome in ("gz_rc_ligada", "gz_rc_inatividade_minutos"):
            self.assertIn(nome, no_cliente)
        combinada = self.env.ref(VISTA)._get_combined_arch()
        for nome in ("gz_rc_ligada", "gz_rc_inatividade_minutos"):
            setting = combinada.xpath("//field[@name='%s']/ancestor::setting[1]" % nome)[0]
            self.assertEqual(setting.get("groups"), "base.group_no_one", nome)
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal_recepcao.inatividade_minutos", "45")
        self.assertEqual(self.Settings.create({}).gz_rc_inatividade_minutos, 45)

    # ── F4.2 ───────────────────────────────────────────────────────────
    def test_f42_so_a_dica_do_para_conferir_e_da_unidade(self):
        from odoo.addons.gz_portal_recepcao.models.res_company import (
            DICAS_DA_UNIDADE, DICAS_PADRAO)
        self.assertEqual(DICAS_DA_UNIDADE, ("conferir",))
        self.unidade.write(dict({"gz_rc_dica_conferir": "Dupla conferência, sempre."},
                                **{"gz_rc_dica_%s" % c: "Texto da unidade %s" % c
                                   for c in DICAS_CONSTANTES}))
        self.assertEqual(self.unidade._gz_rc_dica("conferir"), "Dupla conferência, sempre.")
        for chave in DICAS_CONSTANTES:
            with self.subTest(chave=chave):
                self.assertEqual(self.unidade._gz_rc_dica(chave), DICAS_PADRAO[chave])
                # o campo fica (nada se apaga) e o valor gravado continua lá
                self.assertEqual(self.unidade["gz_rc_dica_%s" % chave],
                                 "Texto da unidade %s" % chave)
        # o relatório usa as partes da dica: também a constante
        self.assertEqual("".join(self.unidade._gz_rc_dica_partes("relatorio")),
                         DICAS_PADRAO["relatorio"])

    def test_f42_as_constantes_ficam_so_leitura_na_tela(self):
        combinada = self.env.ref(VISTA)._get_combined_arch()
        for chave in DICAS_CONSTANTES:
            no = combinada.xpath("//field[@name='gz_rc_dica_%s']" % chave)[0]
            self.assertEqual(no.get("readonly"), "1", chave)
        self.assertFalse(combinada.xpath("//field[@name='gz_rc_dica_conferir']")[0].get("readonly"))

    # ── F4.3 ───────────────────────────────────────────────────────────
    def test_f43_chaves_dormentes_tem_data_e_guarda(self):
        from odoo.addons.gz_portal_recepcao.models.portal_exclusao import \
            PORTAL_EXCLUSAO_DECIDIR_ATE
        from odoo.addons.gz_portal_recepcao.models.saida import SAIDA_ELETRONICA_DECIDIR_ATE
        prazo = fields.Date.to_date("2026-12-28")
        self.assertEqual(SAIDA_ELETRONICA_DECIDIR_ATE, prazo)
        self.assertEqual(PORTAL_EXCLUSAO_DECIDIR_ATE, prazo)
        # nascem desligadas (a instalação nova não liga nada sozinha)
        self.assertFalse(self.unidade.gz_rc_portal_exclusao_eletronica)
        hoje = hoje_da_unidade(self.env, self.env.company)
        dormentes = []
        Parametro = self.env["ir.config_parameter"].sudo()
        if not Parametro.get_param("gz_portal_recepcao.saida_eletronica") == "True" \
                and hoje > SAIDA_ELETRONICA_DECIDIR_ATE:
            dormentes.append("gz_portal_recepcao.saida_eletronica (saída eletrônica)")
        if hoje > PORTAL_EXCLUSAO_DECIDIR_ATE and not any(
                self.env["res.company"].sudo().search([]).mapped(
                    "gz_rc_portal_exclusao_eletronica")):
            dormentes.append("gz_rc_portal_exclusao_eletronica (D8, com o advogado)")
        self.assertFalse(dormentes, "Chave dormente passou da data de decisão (28/12/2026): "
                                    "ligar ou remover o ramo (ENG-8): %s" % ", ".join(dormentes))

    # ── F5.4 ───────────────────────────────────────────────────────────
    def test_f54_glossario_no_backend_do_balcao(self):
        achados = []
        dados = self.env["ir.model.data"].sudo().search([("module", "=", MODULO), ("model", "in", (
            "ir.ui.view", "ir.actions.act_window", "ir.ui.menu"))])
        for dado in dados:
            registro = self.env[dado.model].sudo().browse(dado.res_id).exists()
            if not registro:
                continue
            textos = []
            if dado.model == "ir.ui.view":
                textos = list(_textos(etree.fromstring(registro.arch_db)))
            elif dado.model == "ir.actions.act_window":
                textos = [registro.name or "", registro.help or ""]
            else:
                textos = [registro.name or ""]
            for texto in textos:
                for citacao in CITACOES:
                    texto = texto.replace(citacao, "")
                for termo in PROIBIDOS_BACKEND:
                    if termo in texto:
                        achados.append("%s.%s: %s" % (dado.module, dado.name, termo))
        for nome_modelo in self.env.registry:
            for campo in self.env[nome_modelo]._fields.values():
                if (campo._modules[0] if campo._modules else campo._module) != MODULO:
                    continue
                rotulos = [campo.string or "", campo.help or ""]
                if campo.type == "selection" and isinstance(campo.selection, list):
                    rotulos += [r for _v, r in campo.selection]
                for texto in rotulos:
                    for termo in PROIBIDOS_BACKEND:
                        if termo in texto:
                            achados.append("%s.%s: %s" % (nome_modelo, campo.name, termo))
        self.assertFalse(sorted(set(achados)), "glossário (UX-5) no backend do balcão")

    def test_f54_recusa_do_responsavel_fala_em_pedidos_do_site(self):
        recepcionista = new_test_user(
            self.env, login="rc_d3_2811", groups="base.group_portal,%s" % (
                "gz_portal_recepcao.group_recepcao_contratos"),
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        with self.assertRaises(ValidationError) as recusa:
            self.unidade.sudo().gz_adesao_responsavel_ids = [(4, recepcionista.id)]
        texto = str(recusa.exception)
        self.assertIn("pelos pedidos do site", texto)
        self.assertNotIn("autoatendimento", texto)

    # ── F5.5 ───────────────────────────────────────────────────────────
    def test_f55_lista_vazia_explica_o_seletor(self):
        for xmlid in ACOES_LISTA:
            with self.subTest(acao=xmlid):
                self.assertIn(DICA_SELETOR, self.env.ref(xmlid).help or "")
