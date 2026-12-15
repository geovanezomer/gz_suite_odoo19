# -*- coding: utf-8 -*-
"""FR9 (24/10/2026): o pedido com o termo assinado EM PAPEL (offline), no autoatendimento.

* `_gz_pedido_novo(sem_celular=True)`: o pedido nasce "Preenchendo" sem celular, com
  `assinatura_papel` (campo do servidor);
* o envio gera o termo só como DOCUMENTO (sem pedido no gz_sign, fora da fila do envio) e NENHUMA
  mensagem vai à pessoa (o "recebido", o "em aprovação");
* o termo assinado em papel leva o pedido a "Para conferir" pelo caminho de sempre; o PDF do
  "termo assinado" (e-mail da unidade, conferência) é o papel anexado.

Todos falham em `r7int`."""
import base64
import io

from PIL import Image

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from .test_cadastro_titular import DADOS_TITULAR
from .test_m2_funil_curto import SILENCIO, _M2

CPF = "39053344705"
DEP = {"nome": "Lia Pereira Dias", "data_nascimento": "2016-05-10", "parentesco": "filho",
       "cpf": "", "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}


def _jpeg():
    saida = io.BytesIO()
    Image.new("RGB", (60, 80), (230, 228, 220)).save(saida, format="JPEG")
    return saida.getvalue()


@tagged("post_install", "-at_install", "gz_up_fr9", "gz_adesao_up")
class TestFR9PedidoEmPapel(_M2, HttpCase):

    def _novo(self, **kw):
        return self.env["gz.clinica.adesao"]._gz_pedido_novo(
            CPF, self.coop, self.unidade, valores={"pagina": "teste FR9"}, identificada=True,
            **kw)

    def _enviado(self):
        criado = self._novo(celular="", sem_celular=True)
        self.assertFalse(criado["erro"], criado["erro"])
        pedido = criado["adesao"]
        pedido._gz_salvar_titular(dict(DADOS_TITULAR, email=""), documentos_depois=True,
                                  sem_email_motivo="Termo em papel: sem celular e e-mail agora")
        pessoas = [vals for _d, vals in pedido._gz_validar_dependentes_do_site([dict(DEP)])]
        with mute_logger(*SILENCIO):
            pedido._gz_incluir(pessoas)
        return pedido

    def test_nasce_sem_celular_so_com_a_marca_do_servidor(self):
        self.assertIn("celular", self._novo(celular="")["erro"], "sem a marca, o celular falta")
        criado = self._novo(celular="", sem_celular=True)
        pedido = criado["adesao"]
        self.assertFalse(criado["erro"])
        self.assertEqual(pedido.estado, "identificada")
        self.assertFalse(pedido.celular)
        self.assertTrue(pedido.assinatura_papel)
        equipe = new_test_user(self.env, login="fr9_equipe_adesao", groups="base.group_user",
                               company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        with self.assertRaises(AccessError):
            pedido.with_user(equipe).write({"assinatura_papel": False})
        with self.assertRaises(AccessError):
            self.env["gz.clinica.adesao"].with_user(equipe).create(
                {"cpf": "11144477735", "assinatura_papel": True})
        self.assertNotIn("assinatura_papel", self.env["gz.clinica.adesao"].with_context(
            default_assinatura_papel=True).default_get(["assinatura_papel"]))

    def test_envio_gera_so_o_documento_e_nada_vai_para_a_pessoa(self):
        pedido = self._enviado()
        self.assertEqual(pedido.estado, "aguardando_assinatura")
        termo = pedido._gz_termos_a_assinar()
        self.assertEqual(len(termo), 1)
        self.assertEqual(termo.estado, "gerado")
        self.assertTrue(termo.pdf)
        self.assertFalse(termo.request_id)
        self.assertFalse(termo.envio_pendente)
        self.assertFalse(pedido._gz_avisar("recebido", chave="recebido:teste"))
        self._rodar_fila()
        self.assertFalse(pedido.envio_ids.filtered(lambda e: e.destinatario == "solicitante"))
        # assinado em papel: "Para conferir", sem o "em aprovação" para a pessoa
        foto = _jpeg()
        with mute_logger(*SILENCIO):
            termo._gz_assinar_em_papel(foto, "termo.jpg")
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "pendente")
        self.assertTrue(pedido.assinada_em)
        self._rodar_fila()
        self.assertFalse(pedido.envio_ids.filtered(lambda e: e.destinatario == "solicitante"))
        conteudo, nome = pedido._gz_termo_assinado_pdf()
        self.assertEqual(base64.b64decode(conteudo), foto)
        self.assertEqual(nome, termo.papel_nome)
        self.assertEqual(pedido._gz_situacao_termo(termo), "Assinado em papel")
        self.assertIn("Baixar o termo assinado em papel", str(pedido.termos_html))
