# -*- coding: utf-8 -*-
"""Onda 2 · O2E (C9, D8): o "tirar dependente" do portal do associado vira o termo de exclusão.

C9: o portal (`/my/dependentes/<id>/desvincular`) gravava `ativo=False` em `sudo`, sem termo e sem
o lembrete "avise a cooperativa". Agora cria o MESMO termo de exclusão da recepção (FR14,
`gz_rc_saida = "exclusao"`), sem mexer no vínculo; o dependente sai na assinatura e a área mostra o
lembrete. Só a própria família: outro associado não pede para dependente alheio.

D8: a assinatura no celular do termo pedido no portal é por UNIDADE e nasce desligada (depende do
advogado). O cancelamento do titular continua presencial.

Vermelhos no main 64d70ca: o portal desliga o vínculo na hora (nenhum termo), devolve o nome do
dependente alheio na recusa, e a chave `gz_rc_portal_exclusao_eletronica` não existe.

Rodar: --test-tags gz_o2e
"""
import base64
from urllib.parse import parse_qs, urlparse

from odoo import Command
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO
from odoo.tests import HttpCase, tagged

from .comum import AREA, ATO, CSRF, jpeg, codigo_da_folha
from .comum_r3 import CPF_DIGITOS
from .comum_r4 import _R4
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

SAIDA = AREA + "/saida"
MEUS = "/my/dependentes"
#: a chave global da FR14 (literal: o teste carrega também contra o código antigo)
PARAMETRO_ELETRONICA = "gz_portal_recepcao.saida_eletronica"
SENHA = "o2e-Senha-forte-123"


@tagged("post_install", "-at_install", "gz_o2e", "gz_portal_recepcao")
class TestO2ePortalExclusao(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        # o padrão do dono: a chave global (balcão, exclusão E cancelamento) desligada
        self.env["ir.config_parameter"].sudo().set_param(PARAMETRO_ELETRONICA, "False")
        self.vinculo = self._contrato_aprovado().titular_vinculo_id
        self.titular = self.vinculo.paciente_id
        self.lia = self._familia(self.vinculo).filtered(
            lambda v: v.paciente_id.name == "Lia Pereira Dias")
        self.assertTrue(self.lia, "cenário: a Lia é dependente da família")
        self.usuario = self._usuario_portal(self.titular, "titular_o2e")

    # ── apoio ──────────────────────────────────────────────────────────
    def _usuario_portal(self, parceiro, login):
        return self.env["res.users"].sudo().with_context(no_reset_password=True).create({
            "login": login, "password": SENHA, "partner_id": parceiro.id,
            "group_ids": [Command.set([self.env.ref("base.group_portal").id])],
            "company_id": self.unidade.id, "company_ids": [Command.set(self.unidade.ids)]})

    def _no_portal(self, usuario):
        self.opener.cookies.clear()
        self.authenticate(usuario.login, SENHA)

    def _pedir(self, usuario, parceiro_id):
        """Como o associado: abre "Meus dependentes" e manda o "Pedir a saída" (o POST da rota)."""
        self._no_portal(usuario)
        html = self.url_open(MEUS).text
        csrf = CSRF.search(html).group(1)
        with mute_logger(*SILENCIO):
            resposta = self.url_open("%s/%d/desvincular" % (MEUS, parceiro_id),
                                     data={"csrf_token": csrf}, allow_redirects=False)
        self.assertIn(resposta.status_code, (302, 303), resposta.text[-800:])
        destino = resposta.headers.get("Location", "")
        return destino, parse_qs(urlparse(destino).query)

    def _termos(self):
        return self.env["gz.contrato"].sudo().search(
            [("gz_rc_saida", "=", "exclusao"), ("vinculo_id", "=", self.vinculo.id)])

    def _anexar(self, termo):
        self._como(self.recep)
        html = self.url_open(SAIDA + "/%d" % termo.id).text
        dados = {"csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                 "codigo_folha": codigo_da_folha(termo)}
        arquivo = {"arquivo": ("termo.jpg", base64.b64decode(jpeg((20, 90, 20))), "image/jpeg")}
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA + "/%d/anexar" % termo.id, data=dados, files=arquivo,
                                     allow_redirects=False)
        termo.invalidate_recordset()
        return resposta

    # ── C9: o portal pede, não tira ────────────────────────────────────
    def test_portal_pede_o_termo_e_nao_grava_ativo(self):
        _destino, query = self._pedir(self.usuario, self.lia.paciente_id.id)
        self.assertEqual(query.get("saida"), ["papel"], query)
        self.lia.invalidate_recordset()
        self.assertTrue(self.lia.ativo, "o portal não grava `ativo`: a saída é o termo assinado")
        termo = self._termos()
        self.assertEqual(len(termo), 1, "o pedido vira o termo de exclusão da saída")
        self.assertEqual(termo.dependente_vinculo_ids, self.lia)
        self.assertTrue(termo.gz_rc_saida_portal)
        self.assertEqual(termo.company_id, self.unidade)
        self.assertEqual(termo.estado, "gerado")
        self.assertFalse(termo.request_id, "desligada a chave da unidade: nada vai ao celular")
        self.assertTrue(termo.gz_rc_exclusao_motivo, "o caminho de sempre: sai na assinatura")
        # a recepção vê o termo em "Esperando o papel assinado"
        aguardando = self.env["gz.recepcao.saida"]._gz_listas(self.unidade)["aguardando"]
        self.assertIn(termo.id, [t["id"] for t in aguardando])
        # e o associado vê "Saída pedida" no lugar do botão
        self._no_portal(self.usuario)
        self.assertIn("Saída pedida", self.url_open(MEUS).text)

    def test_segundo_pedido_nao_duplica(self):
        self._pedir(self.usuario, self.lia.paciente_id.id)
        _destino, query = self._pedir(self.usuario, self.lia.paciente_id.id)
        self.assertEqual(query.get("saida"), ["ja_pedido"], query)
        self.assertEqual(len(self._termos()), 1)

    def test_assinado_no_papel_tira_lembra_a_cooperativa_e_estorna_os_pontos(self):
        Indicacao = self.env["gz.clinica.indicacao"].sudo()
        indicacao = Indicacao.create({"indicador_id": self.titular.id,
                                      "indicado_id": self.lia.paciente_id.id,
                                      "tipo": "dependente"})
        indicacao.action_confirmar()
        self._pedir(self.usuario, self.lia.paciente_id.id)
        self.assertEqual(indicacao.estado, "confirmada", "o pedido não estorna")
        termo = self._termos()
        self._anexar(termo)
        self.assertEqual(termo.estado, "assinado")
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        self.lia.invalidate_recordset()
        self.vinculo.invalidate_recordset()
        self.assertFalse(self.lia.ativo, "assinado o termo, a Lia sai")
        self.assertTrue(self.vinculo.ativo, "o titular continua")
        self.assertIn("exclusão de Lia Pereira Dias da UC", self.url_open(AREA).text,
                      "o lembrete \"avise a cooperativa\" de sempre")
        indicacao.invalidate_recordset()
        self.assertEqual(indicacao.estado, "cancelada", "os pontos voltam na saída")

    def test_outro_associado_nao_pede_para_dependente_alheio(self):
        """Autorização por objeto: o id da URL é de dependente de OUTRA família → a frase fixa,
        nada nasce, e o nome da pessoa não volta na resposta."""
        estranho = self.env["res.partner"].sudo().create({
            "name": "Estela Estranha O2E", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("571204338")})
        intruso = self._usuario_portal(estranho, "intruso_o2e")
        destino, query = self._pedir(intruso, self.lia.paciente_id.id)
        self.assertIn("erro", query, destino)
        self.assertNotIn("Lia", destino, "nenhum dado de quem não é da família")
        self.assertFalse(self._termos())
        self.lia.invalidate_recordset()
        self.assertTrue(self.lia.ativo)
        # nem pelo modelo direto
        with self.assertRaises(Exception):
            estranho.with_user(intruso).gz_portal_pedir_exclusao(self.lia.paciente_id)
        self.assertFalse(self._termos())

    def test_unidade_sem_a_gestao_de_contratos_fica_a_solicitacao(self):
        self.unidade.sudo().gz_rc_ligada = False
        _destino, query = self._pedir(self.usuario, self.lia.paciente_id.id)
        self.assertEqual(query.get("saida"), ["pedido"], query)
        self.assertFalse(self._termos())
        self.lia.invalidate_recordset()
        self.assertTrue(self.lia.ativo)
        self.assertTrue(self.env["gz.clinica.solicitacao.cadastro"].sudo().search(
            [("paciente_id", "=", self.lia.paciente_id.id), ("tipo", "=", "exclusao")]))

    # ── D8: a assinatura no celular, por unidade, desligada por padrão ──
    def test_chave_nasce_desligada_nas_unidades(self):
        empresas = self.env["res.company"].sudo().search([])
        self.assertFalse(any(empresas.mapped("gz_rc_portal_exclusao_eletronica")))
        campo = self.env["res.company"]._fields["gz_rc_portal_exclusao_eletronica"]
        self.assertIn("PARECER JURÍDICO", campo.help)

    def test_chave_ligada_vai_ao_celular_e_sai_na_assinatura(self):
        self.unidade.sudo().gz_rc_portal_exclusao_eletronica = True
        self.assertTrue(self.env["gz.recepcao.log"].sudo().search(
            [("ato", "=", "mudou_portal_exclusao_eletronica"),
             ("empresa_id", "=", self.unidade.id)]), "a mudança fica registrada")
        _destino, query = self._pedir(self.usuario, self.lia.paciente_id.id)
        termo = self._termos()
        self.assertEqual(query.get("saida"), ["link"], (query, termo.envio_erro))
        self.assertEqual(termo.estado, "em_assinatura")
        self.lia.invalidate_recordset()
        self.assertTrue(self.lia.ativo, "enviar não tira: só a assinatura")
        with mute_logger(*SILENCIO):
            termo.request_id.signatario_ids.filtered(
                lambda s: s.funcao != "copia" and s.state != "assinado")[:1] \
                ._gz_registrar_assinatura(aceite="T")
        termo.invalidate_recordset()
        self.assertEqual(termo.estado, "assinado")
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)
        self.lia.invalidate_recordset()
        self.assertFalse(self.lia.ativo)
        cooperativa = self.env["gz.recepcao.saida"]._gz_listas(self.unidade)["cooperativa"]
        self.assertIn(termo.id, [t["id"] for t in cooperativa], "o lembrete à cooperativa")

    def test_cancelamento_do_titular_continua_presencial(self):
        """A chave do portal é só da exclusão: com ela ligada (e a global desligada), o termo de
        cancelamento não vai ao celular."""
        self.unidade.sudo().gz_rc_portal_exclusao_eletronica = True
        self._como(self.recep)
        html = self.url_open(SAIDA).text
        with mute_logger(*SILENCIO):
            pagina = self.url_open(SAIDA, data={"csrf_token": CSRF.search(html).group(1),
                                                "etapa": "buscar", "tipo": "cancelamento",
                                                "cpf": CPF_DIGITOS})
            resposta = self.url_open(SAIDA, data={
                "csrf_token": CSRF.search(pagina.text).group(1),
                "ato": ATO.search(pagina.text).group(1), "etapa": "salvar",
                "tipo": "cancelamento", "cpf": CPF_DIGITOS, "motivo": "custo",
                "modo": "eletronica"}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("está desligada", resposta.text)
        self.vinculo.invalidate_recordset()
        self.assertTrue(self.vinculo.ativo)
