# -*- coding: utf-8 -*-
"""Pacote 0811n, grupo C (avaliação da suíte de 11/11/2026), na página de assinatura.

- UIX-04: rótulo sem `for` e campo sem `id` — tocar no rótulo não focava o campo e o leitor de
  tela lia "campo de texto" sem nome (CPF, assinatura, "digite seu nome", código, anexos).
- UIX-05: "Limpar" ao lado do quadro de assinatura era `btn-sm` (≈ 31 px) — o pior alvo da página.

Confere o QWeb do modelo `portal_assinar`: todo campo visível tem rótulo ligado (`for` → `id`, ou
o campo dentro do `<label>`); o quadro de desenho (não rotulável) tem `aria-labelledby`.
"""
from lxml import etree

from odoo.tests import TransactionCase, tagged

VISIVEIS = ("input", "textarea", "select")


@tagged("post_install", "-at_install", "gz_sign_exp", "gz_lote_c_1111")
class TestLoteC1111Assinatura(TransactionCase):

    def _arvore(self):
        vista = self.env.ref("gz_sign.portal_assinar")
        return etree.fromstring(vista.arch_db.encode() if isinstance(vista.arch_db, str)
                                else vista.arch_db)

    def test_uix04_todo_campo_visivel_tem_rotulo_ligado(self):
        arvore = self._arvore()
        # `for`/`id` fixos ou pela mesma expressão QWeb (`t-att-for` = `t-att-id`: os anexos)
        alvos = {rotulo.get("for") or rotulo.get("t-att-for") for rotulo in arvore.iter("label")}
        alvos.discard(None)
        sem_rotulo = []
        for campo in arvore.iter(*VISIVEIS):
            if campo.get("type") == "hidden":
                continue
            dentro = any(pai.tag == "label" for pai in campo.iterancestors())
            if not dentro and (campo.get("id") or campo.get("t-att-id")) not in alvos:
                sem_rotulo.append(campo.get("name") or campo.get("t-att-name") or campo.tag)
        self.assertFalse(sem_rotulo, "campos sem rótulo ligado: %s" % sem_rotulo)

    def test_uix04_quadro_da_assinatura_tem_nome(self):
        arvore = self._arvore()
        quadro = arvore.xpath("//canvas[@id='gz_sign_canvas']")[0]
        rotulo = quadro.get("aria-labelledby")
        self.assertTrue(rotulo)
        self.assertTrue(arvore.xpath("//*[@id='%s']" % rotulo))

    def test_uix05_limpar_e_um_botao_de_tamanho_normal(self):
        limpar = self._arvore().xpath("//button[@id='gz_sign_limpar']")[0]
        classes = limpar.get("class").split()
        self.assertNotIn("btn-sm", classes)
        self.assertIn("btn-outline-secondary", classes)
