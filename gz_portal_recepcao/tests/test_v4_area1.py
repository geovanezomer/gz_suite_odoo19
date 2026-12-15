# -*- coding: utf-8 -*-
"""V4-AREA1 (conselho V3, decisões do dono de 09/11 19:04/19:07/22:21) — a lógica da Gestão de
Contratos:

* item 1 (BUG-01): "Desfazer saída" e o LEMBRETE da cooperativa (o aviso é manual, da recepção):
  antes do aviso, a linha "exclusão de X" sai; depois do aviso, entra "X voltou à UC Y (saída
  desfeita)" — no pedido do "Editar contrato" e no termo da "Exclusão ou cancelamento";
* item 5: UMA pergunta só, "Já enviou?" — sem o "Não vou enviar", e o "Já avisei" dos lembretes
  vira o "Sim" da mesma pergunta (V15, dono 10/11 13:03: a pergunta de segunda-feira voltou);
* item 15 (OPS-1): a "Saída" do dependente num lugar só, para o gestor (só leitura);
* item 16 (OPS-2): o resumo semanal lista as exclusões e cancelamentos com o número do termo; a
  tela pede a foto do papel com o número visível.

Vermelhos contra `int_0811c` (antes do V4-AREA1): a linha "exclusão de X" ficava depois de desfazer
e nada pedia o aviso da volta; a pergunta de segunda e o "Não vou enviar" existiam; não havia a
"Saída" no vínculo nem as saídas no resumo semanal."""
import re
from datetime import timedelta

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from . import test_fr14_saida as _fr14
from . import test_r4c_lembrete_cooperativa as _r4c
from .comum import AREA, ATO, CSRF
from .comum_r3 import CPF_DIGITOS
from .comum_r4 import UC_ATUAL, _R4

LIA = "Lia Pereira Dias"
VOLTOU = "%s voltou à UC %s (saída desfeita)" % (LIA, UC_ATUAL)


@tagged("post_install", "-at_install", "gz_up_v4", "gz_portal_recepcao")
class TestV4Area1(_R4, HttpCase):

    # os mesmos caminhos dos testes do R4c (Editar contrato) e da FR14 (Exclusão ou cancelamento)
    _excluir_lia = _r4c.TestR4cLembreteCooperativa._excluir_lia
    _buscar = _fr14.TestFr14Saida._buscar
    _salvar = _fr14.TestFr14Saida._salvar
    _termo = _fr14.TestFr14Saida._termo
    _anexar = _fr14.TestFr14Saida._anexar
    _fora_dos_7_dias = _fr14.TestFr14Saida._fora_dos_7_dias

    def _lia(self, pedido):
        """O vínculo da Lia (já desligado: fora da família ativa)."""
        return self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("titular_id", "=", pedido.titular_vinculo_id.paciente_id.id),
            ("paciente_id.name", "=", LIA)], limit=1)

    def _desfazer(self, vinculo):
        vinculo.with_user(self.gestor).gz_desfazer_saida("Desligada por engano.")
        vinculo.invalidate_recordset()
        self.assertTrue(vinculo.ativo)

    def _sem_comunicacao_automatica(self):
        """Dono 22:21: nada de e-mail, mensagem, atividade ou fila à cooperativa."""
        self.assertFalse(self.env["mail.activity"].sudo().search(
            [("summary", "ilike", "cooperativa")]))
        self.assertFalse(self.env["mail.mail"].sudo().search(
            [("body_html", "ilike", "voltou à UC")]))

    def _exclusao_fr14(self):
        self.env["ir.config_parameter"].sudo().set_param(_fr14.PARAMETRO_ELETRONICA, "False")
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._fora_dos_7_dias()
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == LIA)
        _p, resposta = self._salvar("exclusao", CPF_DIGITOS, "pedido_titular", dep=str(lia.id))
        termo = self._termo(resposta)
        self._anexar(termo)
        lia.invalidate_recordset()
        self.assertFalse(lia.ativo)
        return vinculo, lia, termo

    # ── item 1 (BUG-01): o pedido do "Editar contrato" ─────────────────
    def test_desfazer_antes_do_aviso_tira_a_linha_da_exclusao(self):
        pedido, _termo = self._excluir_lia()
        lia = self._lia(pedido)
        self.assertEqual(pedido.gz_rc_coop_lembrete,
                         "exclusão de %s da UC %s" % (LIA, UC_ATUAL))
        self._desfazer(lia)
        pedido.invalidate_recordset()
        self.assertFalse(pedido.gz_rc_coop_lembrete, "a exclusão não avisada sai do lembrete")
        self._como(self.recep)
        self.assertNotIn("exclusão de %s" % LIA, self.url_open(AREA).text)
        self._sem_comunicacao_automatica()

    def test_desfazer_depois_do_aviso_pede_avisar_a_volta(self):
        pedido, _termo = self._excluir_lia()
        lia = self._lia(pedido)
        # a recepção avisou a cooperativa e respondeu "Sim" ao "Já enviou?" do lembrete
        self._como(self.recep)
        caminho = AREA + "/pedido/%d/cooperativa_avisada" % pedido.id
        resposta, _ato = _r4c.TestR4cLembreteCooperativa._ja_avisei(
            self, caminho, self.url_open(AREA).text)
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido.invalidate_recordset()
        self.assertFalse(pedido.gz_rc_coop_lembrete)
        self._desfazer(lia)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.gz_rc_coop_lembrete, VOLTOU)
        dia = self.url_open(AREA).text
        self.assertIn("Lembrete: avise a cooperativa — " + VOLTOU, dia)
        self.assertIn("A recepção avisa. Já enviou?", dia)
        self._sem_comunicacao_automatica()

    # ── item 1 (BUG-01): o termo da "Exclusão ou cancelamento" (FR14) ──
    def test_fr14_desfazer_antes_do_aviso_fecha_o_lembrete(self):
        _vinculo, lia, termo = self._exclusao_fr14()
        self.assertIn("exclusão de %s" % LIA, self.url_open(AREA).text)
        self._desfazer(lia)
        termo.invalidate_recordset()
        self.assertTrue(termo.gz_rc_saida_coop_em, "nada a avisar: o lembrete fecha")
        self.assertFalse(termo.gz_rc_coop_voltou)
        self.assertNotIn("exclusão de %s" % LIA, self.url_open(AREA).text)
        self._sem_comunicacao_automatica()

    def test_fr14_desfazer_depois_do_aviso_reabre_com_a_volta(self):
        _vinculo, lia, termo = self._exclusao_fr14()
        html = self.url_open(_fr14.SAIDA + "/%d" % termo.id).text
        with mute_logger(*SILENCIO):
            self.url_open(_fr14.SAIDA + "/%d/cooperativa" % termo.id, data={
                "csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1)},
                allow_redirects=False)
        termo.invalidate_recordset()
        self.assertTrue(termo.gz_rc_saida_coop_em)
        self._desfazer(lia)
        termo.invalidate_recordset()
        self.assertFalse(termo.gz_rc_saida_coop_em, "o lembrete volta")
        self.assertEqual(termo.gz_rc_coop_voltou, LIA)
        self.assertIn("voltou à UC", termo._gz_rc_saida_lembrete())
        self.assertIn("%s voltou à UC" % LIA, self.url_open(AREA).text)
        self._sem_comunicacao_automatica()

    # ── item 5: UMA pergunta só, "Já enviou?" ──────────────────────────
    def test_uma_pergunta_so(self):
        """Sem o "Não vou enviar" (o servidor não aceita mais a resposta "nao") e sem o "Já avisei"
        nos lembretes. V15 (dono, 10/11 13:03): a pergunta de segunda-feira VOLTOU — ela convive
        com o "Já enviou?" (os testes dela são os da FR13 e da 2610n)."""
        self._como(self.recep)
        self.assertTrue(hasattr(self.env["gz.recepcao.envio.semana"], "_gz_pergunta"))
        # o "Não vou enviar" saiu: a resposta "nao" não grava nada
        relatorio = self.url_open(AREA + "/relatorio").text
        self.assertNotIn("Não vou enviar", relatorio)
        self.assertNotIn("Sim, enviei", relatorio)
        Exportacao = self.env["gz.recepcao.exportacao"]
        self.assertFalse(Exportacao._gz_responder(_AtorFalso(self.unidade), Exportacao.browse(),
                                                  "nao")["ok"])

    def test_lembrete_pergunta_ja_enviou(self):
        pedido, _termo = self._excluir_lia()
        self._como(self.recep)
        dia = self.url_open(AREA).text
        self.assertNotIn("Já avisei", dia)
        self.assertIn("A recepção avisa. Já enviou?", dia)
        botao = re.search(r'action="%s/pedido/%d/cooperativa_avisada".*?<button[^>]*>([^<]*)</button>'
                          % (re.escape(AREA), pedido.id), dia, re.S)
        self.assertTrue(botao)
        self.assertEqual(botao.group(1).strip(), "Sim")

    # ── item 15 (OPS-1): a "Saída" do dependente num lugar só ──────────
    def test_saida_do_dependente_num_lugar_so(self):
        _vinculo, lia, termo = self._exclusao_fr14()
        with self.assertRaises(AccessError):
            lia.with_user(self.recep).action_gz_rc_ver_saida()
        acao = lia.with_user(self.gestor).action_gz_rc_ver_saida()
        self.assertEqual((acao["res_model"], acao["res_id"]), (lia._name, lia.id))
        ficha = lia.with_user(self.gestor)
        self.assertTrue(ficha.gz_rc_sai_em)
        self.assertTrue(ficha.gz_rc_sai_por)
        self.assertEqual(ficha.gz_rc_sai_termo_id, termo)
        self.assertEqual(ficha.gz_rc_sai_termo_meio, "Em papel")
        self.assertTrue(ficha.gz_rc_sai_papel, "o papel assinado abre daqui")
        self.assertIn("Ainda não constou", ficha.gz_rc_sai_relatorio)
        self.assertFalse(ficha.gz_rc_sai_desfeita)
        self._desfazer(lia)
        lia.invalidate_recordset()
        self.assertIn("Desligada por engano.", lia.with_user(self.gestor).gz_rc_sai_desfeita)

    # ── item 16 (OPS-2): o resumo semanal e a foto com o número ────────
    def test_resumo_semanal_lista_as_saidas_com_o_numero_do_termo(self):
        _vinculo, _lia, termo = self._exclusao_fr14()
        Semanal = self.env["gz.recepcao.relatorio.semanal"]
        agora = termo.data_assinatura
        dados = Semanal._gz_dados(self.unidade, agora - timedelta(days=1),
                                  agora + timedelta(minutes=1))
        self.assertEqual([x["numero"] for x in dados["saidas"]], [termo.name])
        self.assertIn("Exclusão", dados["saidas"][0]["extra"])
        corpo = str(self.env["ir.qweb"].sudo()._render(
            "gz_portal_recepcao.email_relatorio_semanal", {"d": dados}))
        self.assertIn(termo.name, corpo)
        self.assertNotIn(LIA, corpo, "sem dado do associado no e-mail")

    def test_tela_pede_a_foto_com_o_numero_do_termo(self):
        self.env["ir.config_parameter"].sudo().set_param(_fr14.PARAMETRO_ELETRONICA, "False")
        vinculo = self._contrato_aprovado().titular_vinculo_id
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == LIA)
        _p, resposta = self._salvar("exclusao", CPF_DIGITOS, "pedido_titular", dep=str(lia.id))
        termo = self._termo(resposta)
        html = self.url_open(_fr14.SAIDA + "/%d" % termo.id).text
        self.assertIn("com o número do termo (%s) visível" % termo.name, html)


class _AtorFalso:
    """O mínimo do ator para o `_gz_responder` (a unidade)."""

    def __init__(self, unidade):
        self.unidade = unidade
