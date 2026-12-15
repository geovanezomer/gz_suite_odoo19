# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 2, O2A — o cancelamento na Gestão de Contratos
("Exclusão ou cancelamento") e o termo de saída ainda por assinar.

* **D3.** No cancelamento, a recepção marca as consultas que a família quer DESMARCAR (as outras
  ficam como particulares, o padrão). A escolha vai no termo e vale na assinatura.
* **C7 / BUG-04.** O titular cancelado por outro caminho (o Odoo, a remessa) encerra o termo de
  EXCLUSÃO da Gestão de Contratos ainda esperando o papel: "Cancelado", com o motivo.

Vermelho contra o main 64d70ca: a escolha não existia (a consulta continuava pelo convênio) e o
termo de exclusão continuava "esperando o papel assinado". Rodar: --test-tags gz_o2a
"""
import base64
import re

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, ATO, CSRF, jpeg, codigo_da_folha
from .comum_r3 import CPF_DIGITOS
from .comum_r4 import _R4

SAIDA = AREA + "/saida"
PARAMETRO_ELETRONICA = "gz_portal_recepcao.saida_eletronica"


@tagged("post_install", "-at_install", "gz_o2a", "gz_o2a_balcao", "gz_portal_recepcao")
class TestO2aSaidaCancelamento(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(PARAMETRO_ELETRONICA, "False")

    def _buscar(self, tipo):
        html = self.url_open(SAIDA).text
        with mute_logger(*SILENCIO):
            return self.url_open(SAIDA, data={"csrf_token": CSRF.search(html).group(1),
                                              "etapa": "buscar", "tipo": tipo,
                                              "cpf": CPF_DIGITOS})

    def _salvar(self, tipo, motivo, **extra):
        pagina = self._buscar(tipo)
        self.assertEqual(pagina.status_code, 200, pagina.text[-800:])
        dados = {"csrf_token": CSRF.search(pagina.text).group(1),
                 "ato": ATO.search(pagina.text).group(1), "etapa": "salvar", "tipo": tipo,
                 "cpf": CPF_DIGITOS, "motivo": motivo}
        dados.update(extra)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA, data=dados, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        return pagina, self.env["gz.contrato"].sudo().browse(numero)

    def _anexar(self, termo):
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        dados = {"csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                 "codigo_folha": codigo_da_folha(termo)}
        arquivo = {"arquivo": ("termo.jpg", base64.b64decode(jpeg((20, 90, 20))), "image/jpeg")}
        with mute_logger(*SILENCIO):
            self.url_open(SAIDA + "/%d/anexar" % termo.id, data=dados, files=arquivo,
                          allow_redirects=False)
        termo.invalidate_recordset()

    def _consulta(self, paciente, horas):
        medico = self.env["hr.employee"].sudo().create({
            "name": "Profissional O2A %s" % horas, "is_profissional_saude": True,
            "company_id": self.unidade.id})
        return self.env["gz.clinica.consulta"].sudo().with_company(self.unidade).create({
            "paciente_id": paciente.id, "profissional_id": medico.id,
            "company_id": self.unidade.id,
            "data_hora": fields.Datetime.now() + relativedelta(days=4, hours=horas)})

    def test_cancelamento_grava_a_escolha_das_consultas(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        manter = self._consulta(vinculo.paciente_id, 1)
        desmarcar = self._consulta(vinculo.paciente_id, 3)
        self.assertEqual(desmarcar.convenio_id, vinculo.convenio_id, "o cenário: pelo convênio")
        pagina, termo = self._salvar("cancelamento", "nao_usa", desmarcar=[str(desmarcar.id)])
        self.assertIn('name="desmarcar" value="%d"' % desmarcar.id, pagina.text,
                      "a tela oferece a escolha por consulta")
        self.assertEqual(termo.gz_rc_saida_desmarcar, [desmarcar.id])
        self.assertEqual(desmarcar.estado, "agendada", "nada muda antes da assinatura")
        self._anexar(termo)
        self.assertEqual(termo.estado, "assinado")
        self.assertFalse(vinculo.ativo)
        self.assertEqual(desmarcar.estado, "cancelada")
        self.assertEqual(desmarcar.gz_saida_convenio_escolha, "desmarcar")
        self.assertEqual(manter.estado, "agendada")
        self.assertEqual(manter.gz_saida_convenio_escolha, "particular")
        self.assertFalse(manter.convenio_id)

    def test_cancelado_pelo_odoo_encerra_o_termo_de_exclusao_aberto(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        dep = self._familia(vinculo)[:1]
        self.assertTrue(dep, "o cenário precisa de um dependente")
        _pagina, termo = self._salvar("exclusao", "pedido_titular", dep=str(dep.id))
        self.assertIn(termo.estado, ("rascunho", "gerado", "em_assinatura"))
        self.assertTrue(any(termo.name in frase
                            for frase in vinculo.gz_previa_cancelamento()["abertos"]))
        vinculo.gz_cancelar_contrato("Pedido pelo telefone ao gestor")
        termo.invalidate_recordset()
        self.assertEqual(termo.estado, "cancelado", "o termo aberto da família é encerrado")
        self.assertIn("contrato cancelado", termo.gz_rc_saida_resultado or "")
