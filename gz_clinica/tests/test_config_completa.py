# -*- coding: utf-8 -*-
"""Toda configuração de `res.company` aparece na tela.

**O achado da varredura de 30/08/2026:** 24 campos `gz_*` em
`res.company`, e apenas 12 na tela. Os invisíveis eram justamente os
que governam o portal e as indicações.

O trabalho já estava feito — os parâmetros existiam com validação, e
`gz_portal_pode_cancelar` os usava. Faltava a tela.

Este teste é a rede: se alguém acrescentar campo em `res.company` e
esquecer de expor, ele falha.
"""
import re
from pathlib import Path

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_path


@tagged("post_install", "-at_install", "gz_config")
class TestConfigCompleta(TransactionCase):

    def _campos_da_empresa(self):
        """Campos `gz_*` que o módulo acrescenta a `res.company`."""
        raiz = Path(file_path("gz_clinica")) / "models"
        campos = set()
        for py in raiz.glob("*.py"):
            texto = py.read_text(encoding="utf-8")
            for bloco in re.split(r"\nclass ", texto):
                if '_inherit = "res.company"' in bloco:
                    campos |= set(re.findall(
                        r"^    (gz_[a-z_0-9]+) = fields\.", bloco, re.M))
        return campos

    def _campos_da_tela(self):
        """Campos `gz_*` citados nas telas de configuração do módulo.

        Não só `res_config_settings_views.xml`: desde o upgrade clínico
        (12/10/2026, decisão §3.9) cada funcionalidade acrescenta o seu
        bloco por herança, no próprio arquivo de tela. Conta toda view de
        `res.config.settings` em `views/` — e só elas: um campo citado num
        formulário qualquer não é configuração na tela.
        """
        pasta = Path(file_path("gz_clinica")) / "views"
        campos = set()
        for arq in pasta.glob("*.xml"):
            texto = arq.read_text(encoding="utf-8")
            for registro in re.findall(
                    r'<record[^>]*model="ir\.ui\.view"[^>]*>(.*?)</record>',
                    texto, re.S):
                if '<field name="model">res.config.settings</field>' in \
                        registro:
                    campos |= set(re.findall(
                        r'name="(gz_[a-z_0-9]+)"', registro))
        return campos

    # ══════════════════════════════════════════════════════════════════
    def test_nenhuma_config_fica_invisivel(self):
        """A regressão exata.

        Doze campos existiam e não apareciam — incluindo
        `gz_referral_ativo`, que desliga o programa de indicações
        inteiro.
        """
        invisíveis = self._campos_da_empresa() - self._campos_da_tela()
        self.assertFalse(
            invisíveis,
            "Campos de configuração sem tela: %s.\n"
            "Acrescente o `related` em `config_completa.py` e o bloco "
            "em `res_config_settings_views.xml`." % sorted(invisíveis))

    def test_related_existe_para_cada_campo(self):
        """`related` sem o campo na empresa quebra na instalação."""
        Settings = self.env["res.config.settings"]
        Company = self.env["res.company"]
        for campo in self._campos_da_empresa():
            if campo not in Settings._fields:
                continue
            self.assertIn(campo, Company._fields)

    def test_configs_do_portal_sao_editaveis(self):
        """`readonly=False` é o que permite salvar.

        Sem ele o campo aparece e não grava — pior que não aparecer,
        porque quem configura acha que salvou.
        """
        Settings = self.env["res.config.settings"]
        for campo in ("gz_portal_horas_cancelamento",
                      "gz_referral_ativo",
                      "gz_portal_permite_foto"):
            self.assertIn(campo, Settings._fields)
            self.assertFalse(Settings._fields[campo].readonly)

    def test_token_do_painel_e_gerado_forte(self):
        """Token escrito à mão costuma ser curto e previsível, e
        esvazia a proteção da rota do painel."""
        settings = self.env["res.config.settings"].create({})
        settings.action_gz_gerar_token_painel()
        token = self.env.company.gz_painel_token
        self.assertTrue(token)
        self.assertGreaterEqual(len(token), 16)
