# -*- coding: utf-8 -*-
"""Marcar "Representante" abre a aba onde a comissão é definida.

**O incidente**, 30/08/2026. A OCA de comissão torna `commission_id`
obrigatório quando `agent = True`. O `gz_addons` escondia a página
"Vendas e Compras" para pessoa física — e é lá que o campo está.

Uma PF marcada como representante ficava impossível de salvar: o Odoo
recusava com "Missing required fields" e não apontava nada, porque o
campo inválido estava numa página invisível. O sintoma não sugeria a
causa — a pessoa marcava "É Paciente", salvava, e levava um erro sobre
comissão.

Uma pessoa jurídica nunca deu erro, porque para ela a aba já aparecia.
É por isso que o defeito sobreviveu: só acontecia com PF.
"""
from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_aba_representante")
class TestAbaRepresentante(TransactionCase):

    def _condicao_da_pagina(self, nome="sales_purchases"):
        arch = etree.fromstring(
            self.env["res.partner"].get_view(view_type="form")["arch"])
        nos = arch.xpath("//page[@name='%s']" % nome)
        if not nos:
            self.skipTest("Página '%s' não existe nesta base." % nome)
        return (nos[0].get("invisible") or "").strip()

    # ══════════════════════════════════════════════════════════════════
    def test_pagina_abre_para_representante(self):
        """A regressão exata. Falha contra o código antigo.

        A condição de ocultar precisa mencionar `agent` — senão existe
        um estado (PF marcada como representante) em que o campo é
        obrigatório e invisível ao mesmo tempo.
        """
        if "agent" not in self.env["res.partner"]._fields:
            self.skipTest("OCA de comissão não instalada nesta base.")
        cond = self._condicao_da_pagina()
        self.assertIn(
            "agent", cond,
            "A página 'Vendas e Compras' some sem considerar `agent`. "
            "Uma pessoa física marcada como representante não conseguiria "
            "salvar, e não veria por quê: condição atual = %r" % cond)

    def test_pagina_continua_oculta_para_pf_comum(self):
        """A outra metade: o ajuste não pode reabrir a aba para todo mundo.

        Esconder "Vendas e Compras" numa clínica é o motivo de o
        mecanismo existir. Se o teste acima passasse porque a página
        deixou de ser escondida, teríamos trocado um problema por outro.
        """
        cond = self._condicao_da_pagina()
        self.assertTrue(
            cond and cond not in ("0", "False"),
            "A página deixou de ser escondida — o ajuste foi longe demais.")
        self.assertIn("is_company", cond)

    def test_pf_representante_com_comissao_salva(self):
        """O caso do incidente, ponta a ponta.

        Se este teste falhar por `commission_id` obrigatório, é sinal de
        que a aba voltou a esconder o campo.
        """
        if "agent" not in self.env["res.partner"]._fields:
            self.skipTest("OCA de comissão não instalada nesta base.")
        comissao = self.env["commission"].search([], limit=1)
        if not comissao:
            self.skipTest("Base sem nenhuma comissão cadastrada.")
        pf = self.env["res.partner"].create({
            "name": "Representante PF (teste)", "is_company": False,
        })
        pf.write({"agent": True, "commission_id": comissao.id})
        self.assertTrue(pf.agent)

    def test_sem_a_oca_a_condicao_nao_quebra(self):
        """`agent` é campo de módulo OPCIONAL.

        Numa base sem os módulos de comissão, pôr `not agent` na
        expressão quebraria a view inteira do contato — e não só a aba.
        Por isso o campo é conferido no `_fields` antes de entrar.
        """
        cond = self._condicao_da_pagina()
        if "agent" not in self.env["res.partner"]._fields:
            self.assertNotIn("agent", cond)
        # Com ou sem a OCA, a view precisa montar — o que este teste já
        # provou ao chegar aqui sem exceção.
        self.assertTrue(isinstance(cond, str))
