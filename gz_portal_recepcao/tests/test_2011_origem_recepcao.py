# -*- coding: utf-8 -*-
"""20/11/2026 (dono): a origem "Recepção" separada pelo jeito de assinar.

"No fechamento Geral, temos o canal Recepção; preciso separar os que foram assinados com Link e os
que foram assinados em Papel: 'Recepção - Link Assinatura' e 'Recepção - Assinatura Presencial'."
* a origem "Recepção" (D-R2) passa a se chamar "Recepção - Link Assinatura";
* nova origem "Recepção - Assinatura Presencial": o pedido da recepção que nasce em papel, e o que
  passa a papel depois (o Plano B: o termo anexado assinado à mão);
* na atualização, os leads de "Recepção" com termo assinado em papel passam a "Presencial".
No "Fechamentos Comercial" (sem papel) a recepção aparece, então, como "Recepção - Link Assinatura".

Vermelho contra 0811z3 (be01048): a origem nova não existia e "Recepção" não mudava com o papel."""
import base64
import importlib.util
import os

from odoo.tests import HttpCase, tagged

from .comum import jpeg

from .test_fr9_papel import _Papel

LINK = "gz_portal_recepcao.utm_origem_recepcao"
PRESENCIAL = "gz_portal_recepcao.utm_origem_recepcao_presencial"


@tagged("post_install", "-at_install", "gz_portal_recepcao")
class Test2011OrigemRecepcao(_Papel, HttpCase):

    def _foto(self):
        return base64.b64decode(jpeg((240, 240, 230), (320, 400)))

    def test_os_nomes_das_duas_origens(self):
        self.assertEqual(self.env.ref(LINK).name, "Recepção - Link Assinatura")
        self.assertEqual(self.env.ref(PRESENCIAL).name, "Recepção - Assinatura Física Presencial - Termo de Papel")

    def test_pelo_celular_fica_link(self):
        self.assertEqual(self._enviar().status_code, 303)
        self.assertEqual(self._pedido().lead_id.source_id, self.env.ref(LINK))

    def test_nasceu_em_papel_e_presencial(self):
        self.assertEqual(self._salvar_papel().status_code, 303)
        pedido = self._pedido()
        self.assertEqual(pedido.lead_id.source_id, self.env.ref(PRESENCIAL))
        self.assertEqual(self._anexar(pedido, self._foto()).status_code, 303)
        pedido.lead_id.invalidate_recordset()
        self.assertEqual(pedido.lead_id.source_id, self.env.ref(PRESENCIAL))

    def test_plano_b_passa_de_link_a_presencial(self):
        self.assertEqual(self._enviar().status_code, 303)
        pedido = self._pedido()
        self.assertEqual(pedido.lead_id.source_id, self.env.ref(LINK))
        self.assertEqual(self._anexar(pedido, self._foto()).status_code, 303)
        pedido.lead_id.invalidate_recordset()
        self.assertEqual(pedido.lead_id.source_id, self.env.ref(PRESENCIAL))

    def test_papel_nao_mexe_na_origem_que_nao_e_da_recepcao(self):
        self.assertEqual(self._enviar().status_code, 303)
        pedido = self._pedido()
        outra = self.env["utm.source"].create({"name": "Comercial 2011"})
        pedido.lead_id.sudo().source_id = outra
        self.assertEqual(self._anexar(pedido, self._foto()).status_code, 303)
        pedido.lead_id.invalidate_recordset()
        self.assertEqual(pedido.lead_id.source_id, outra)

    def test_atualizacao_separa_os_antigos(self):
        self.assertEqual(self._enviar().status_code, 303)
        pedido = self._pedido()
        termo = pedido._gz_termos_a_assinar()
        termo.sudo().with_context(gz_contrato_interno=True).write(
            {"estado": "assinado", "assinatura_meio": "papel"})
        link = self.env.ref(LINK)
        link.name = "Recepção"
        pedido.lead_id.sudo().source_id = link
        self.env.flush_all()
        caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                               "migrations", "19.0.6.31.0", "post-migrate.py")
        spec = importlib.util.spec_from_file_location("gz_mig_19_0_6_31_0", caminho)
        mig = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mig)
        mig.migrate(self.env.cr, "19.0.6.30.0")
        self.env.invalidate_all()
        self.assertEqual(link.name, "Recepção - Link Assinatura")
        self.assertEqual(pedido.lead_id.source_id, self.env.ref(PRESENCIAL))
