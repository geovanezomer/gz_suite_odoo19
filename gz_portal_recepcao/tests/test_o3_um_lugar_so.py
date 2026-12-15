# -*- coding: utf-8 -*-
"""Onda 3, Tempo 2 (25/11/2026): a regra do "Editar contrato" mora num lugar só — o núcleo
(`gz_clinica/models/alteracao_contrato.py`). O balcão (`gz_portal_recepcao/models/editar.py`)
lê o formulário, valida o que é da tela e FORMATA; não pode voltar a ter:

* a comparação própria (`_normal`) nem o leitor antigo (`_gz_ler`);
* a regra de identidade (dois documentos = outra pessoa) e a do CPF novo (o do titular, o de outro
  cadastro);
* o corpo do bloqueio da exclusão (multa/permanência do dependente) — só a delegação;
* a conta do limite/trocas/quarentena (`gz_previa_entrada`) — quem confere é a prévia do núcleo.

Vermelho contra o T1 (o2_integra @ 4ef0a89): tudo isso ainda estava no `editar.py`, e a confirmação
não levava a versão da família.

Rodar: --test-tags gz_o3t2
"""
import inspect
import re

from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO
from odoo.addons.gz_portal_recepcao.models import editar

from .comum import AREA, FORM_CONFIRMAR, campos, formulario
from .comum_r4 import _R4

PROIBIDOS = {
    r"\bdef _normal\(": "a comparação própria (`_normal`) — use `alteracao_regra.normal`",
    r"\bdef _gz_ler\(": "o leitor antigo (`_gz_ler`)",
    r"mudou_id": "a regra de identidade (troca × correção) — é `_gz_conferir_correcao_dependente`",
    r"TEXTO_OUTRA_PESSOA": "o texto da troca × correção — é do núcleo",
    r"já está em outro cadastro": "a regra do CPF novo — é `_gz_conferir_cpf_novo`",
    r"é o mesmo do titular": "a regra do CPF novo — é `_gz_conferir_cpf_novo`",
    r"gz_calcular_multa\(": "o bloqueio da exclusão — é `vinculo._gz_bloqueio_exclusao()`",
    r"gz_permanencia_ate": "o bloqueio da exclusão — é `vinculo._gz_bloqueio_exclusao()`",
    r"gz_previa_entrada\(": "o limite, as trocas e a quarentena — são da prévia do núcleo",
}


@tagged("post_install", "-at_install", "gz_o3t2", "gz_portal_recepcao")
class TestO3UmLugarSo(TransactionCase):

    def test_editar_nao_tem_a_regra_do_nucleo(self):
        fonte = inspect.getsource(editar)
        achados = ["%s (%s)" % (padrao, motivo) for padrao, motivo in PROIBIDOS.items()
                   if re.search(padrao, fonte)]
        self.assertFalse(achados, "o editar.py voltou a ter regra do núcleo: %s"
                         % "; ".join(achados))

    def test_editar_usa_a_previa_e_a_aplicacao_do_nucleo(self):
        Editar = self.env["gz.recepcao.editar"]
        self.assertFalse(hasattr(Editar, "_gz_ler"), "o leitor antigo saiu")
        fonte = inspect.getsource(editar.GzRecepcaoEditar)
        self.assertIn("_gz_previa_alteracao(", fonte)
        self.assertIn("_gz_aplicar_alteracao(", fonte)
        # RA-1 (correção 2 da obra 0512): a recusa pronta do núcleo, sem repasse próprio
        self.assertIn("._gz_recusa_saida()", fonte, "o bloqueio delega ao núcleo")
        self.assertFalse(hasattr(Editar, "_gz_bloqueio_exclusao"), "o repasse antigo saiu")
        # a prévia da tela É a do núcleo
        self.assertIn("return self._gz_previa_via_nucleo(",
                      inspect.getsource(editar.GzRecepcaoEditar._gz_previa))


@tagged("post_install", "-at_install", "gz_o3t2", "gz_portal_recepcao")
class TestO3T2VersaoDaFamilia(_R4, HttpCase):
    """A confirmação leva a versão da FAMÍLIA que a prévia do núcleo viu (além da do formulário):
    a gravação refaz a prévia no núcleo e recusa com `TEXTO_MUDOU_CONTRATO` se ela mudou."""

    def test_versao_da_familia_velha_recusa_e_a_certa_grava(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        caminho = AREA + "/editar/%d" % vinculo.id
        # O3T3A (D2): o número da casa muda sem termo; o nascimento do titular ainda gera aditivo
        _h, revisao, _c = self._editar(vinculo, confirmar=False, nascimento="1985-04-13")
        form = formulario(revisao.text, FORM_CONFIRMAR)
        self.assertIsNotNone(form, revisao.text[-1500:])
        envio = dict(campos(form), etapa="confirmar")
        self.assertTrue(envio.get("versao_familia"), "a confirmação leva a versão da família")
        with mute_logger(*SILENCIO):
            velha = self.url_open(caminho, data=dict(envio, versao_familia="0" * 32),
                                  allow_redirects=False)
        self.assertIn("O contrato mudou desde que você abriu esta página", velha.text)
        self.assertFalse(self._pedido_do_vinculo(vinculo), "nada gravado")
        with mute_logger(*SILENCIO):
            certa = self.url_open(caminho, data=envio, allow_redirects=False)
        self.assertEqual(certa.status_code, 303, certa.text[-1500:])
        self.assertTrue(self._pedido_do_vinculo(vinculo).gz_rc_aditivo)
