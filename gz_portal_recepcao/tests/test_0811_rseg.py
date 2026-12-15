# -*- coding: utf-8 -*-
"""Obra 0811 — lote R-SEG, parte 1: os itens de segurança da Gestão de Contratos.

* item 1 (BUG-01 + O1, CD-11) DESFEITO no V3 (dono, 09/11 18:18): a ficha mostra a UC digitada
  INTEIRA (também no cadastro em "Para conferir" e na BUSCAR), sem a trava de "5 UCs erradas"; V4
  (dono, 09/11 após 20:15, como antes da obra): a atendente REDIGITA os 4 últimos números que lê na
  conta de luz e o servidor confere no Aprovar; o Aprovar continua com teto por hora;
* item 7 (BUG-02, CD-13): a requisição atrasada que cai na rotação SUAVE de 3 h não ressuscita a
  sessão que acabou (troca de unidade ou "Sair" em outra aba);
* item 8 (BUG-03, Q6): o e-mail digitado no "Editar contrato" não vai ao aditivo (nem ao refeito
  no "Gerar novo termo"), à parte, ao signatário nem ao cadastro; a migração 19.0.6.14.0 limpa os
  aditivos não assinados (o "só e-mail" decidido pelos dados que sobram);
* O8 (SEG Q-S5): quem preencheu não aprova quando o celular do pedido é compartilhado ou trocado há
  menos de 7 dias (outra recepcionista aprova);
* CD-14: o Editar não recusa "Informe o número da UC" quando a UC antiga do vínculo não tem números;
  o prazo da tarefa da desistência é o dia da UNIDADE (não o fuso de quem registra).

Vermelhos contra a base da obra (o `main` 8f40903 = produção c0735d9 + o andaime L0): o atributo
`data-gz-uc-fim` e a UC na ficha e na lista; nenhum registro nem limite da UC errada; o Aprovar sem
teto; a sessão velha recriada (com `uid`) pela rotação suave; o e-mail digitado no signatário, no
aditivo e no cadastro; o mesmo e-mail sozinho virava aditivo; a migração não existia; a mesma pessoa
aprovava; o Editar recusava pela UC antiga; o prazo da desistência no dia UTC."""
import json
import time
from datetime import datetime, time as hora, timedelta
from unittest.mock import patch

import odoo
from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tests.common import HOST, freeze_time
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import contato_de_teste

from ..controllers import area as area_ctl
from .comum import AREA, CenarioRecepcao, arvore
from .comum_r3 import CELULAR, CPF, SILENCIO, _R3
from .comum_r4 import _R4

UC_SECRETA = "3029-449973"


# ── item 1 + O1: a UC da conferência ─────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class Test0811RsegUc(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()
        for empresa in cls.unidades:
            empresa.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
            empresa._gz_adesao_mensagens_garantir()

    def setUp(self):
        super().setUp()
        for dados in self.dados.values():
            for chave in ("conferir", "conferir_cadastro"):
                dados[chave].sudo().primeiro_envio_em = dados[chave].enviada_em
            cadastro = dados["conferir_cadastro"].sudo()
            cadastro.titular_id.name = cadastro.t_nome
        self.recep1 = self.recep[self.u1.id]
        self.d1 = self.dados[self.u1.id]
        self.cad = self.d1["conferir_cadastro"]
        self.cad.sudo().t_uc = UC_SECRETA
        self.inc = self.d1["conferir"]
        self._entrar(self.recep1)

    def _pagina(self, pedido):
        return AREA + "/pedido/%d" % pedido.id

    def _aprovar(self, pedido, **marcas):
        respostas = dict(self._checklist_ok(pedido), **marcas)
        return self._ato(self._pagina(pedido) + "/aprovar", respostas, self._pagina(pedido))

    # V3 (dono, 09/11 18:18): desfeito o O1/item 1 da 0811a — a UC digitada aparece INTEIRA na
    # ficha (também no cadastro ainda não conferido). V4 (dono, após 20:15): E o item da UC pede
    # os 4 últimos números que a atendente lê na conta de luz (como antes da obra, c0735d9)
    def test_ficha_com_a_uc_digitada_inteira(self):
        html = self.url_open(self._pagina(self.cad)).text
        self.assertNotIn("Confira na conta de luz", html)
        dado = arvore(html).xpath('//*[@data-gz-hl="uc"]')
        self.assertEqual(" ".join(dado[0].text_content().split()), UC_SECRETA)
        self.assertIn("UC digitada", html)
        item = [li for li in arvore(html).xpath('//li[contains(@class, "gz-chk")]')
                if "A UC digitada confere com a conta de luz" in li.text_content()]
        self.assertEqual(len(item), 1)
        self.assertEqual(item[0].xpath('.//input[@type="radio"]'), [], "a UC não é Confere/Não")
        self.assertEqual(item[0].xpath('.//input/@name'), ["uc4"])
        self.assertIn("Digite os 4 últimos números da UC", item[0].text_content())

    def test_busca_com_a_uc_inteira(self):
        cpf = self.cad.cpf
        Consulta = self.env["gz.recepcao.porta"]._gz_ambiente(self.u1)["gz.recepcao.consulta"]
        achado = [r for r in Consulta._gz_buscar(self.u1, cpf)["resultados"]
                  if r.get("pedido_id") == self.cad.id]
        self.assertEqual([r["uc"] for r in achado], [UC_SECRETA])
        self.assertIn(UC_SECRETA, self._post(AREA + "/buscar", {"q": cpf}).text)

    def test_uc_que_nao_confere_nao_aprova(self):
        """V4: os 4 números que não batem (ou incompletos) recusam o Aprovar, quantas vezes for —
        sem registro próprio nem a trava das "5 UCs erradas em 24 h" (que NÃO volta)."""
        for _vez in range(6):
            resposta = self._aprovar(self.cad, uc4="0000")
            self.assertEqual(resposta.status_code, 200)
            self.assertIn("não batem com a UC do cadastro", resposta.text)
        for incompleta in ("", "123", "abcd"):
            self.assertIn("Digite os 4 últimos números da UC que você lê na conta de luz.",
                          self._aprovar(self.cad, uc4=incompleta).text, incompleta)
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "pendente")
        self.assertFalse(self.env["gz.recepcao.log"].sudo().search(
            [("pedido_id", "=", self.cad.id), ("ato", "in", ("uc_nao_confere", "uc_parou"))]),
            "sem o registro nem a trava da UC redigitada")
        resposta = self._aprovar(self.cad, uc4="9973")
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "concluida")

    def test_aprovar_tem_teto_por_hora(self):
        with patch.dict(area_ctl.TETOS, {"aprovou": 1}):
            primeiro = self._aprovar(self.cad, uc4="9973")
            self.assertEqual(primeiro.status_code, 303, self._erros(primeiro.text))
            segundo = self._aprovar(self.inc)
            self.assertEqual(segundo.status_code, 429)
        self.inc.invalidate_recordset()
        self.assertEqual(self.inc.estado, "pendente")


# ── item 7: a rotação suave da sessão ───────────────────────────────────────
@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class Test0811RsegSessao(CenarioRecepcao, HttpCase):
    """BUG-02: a requisição atrasada leu a sessão (unidade ALF) ANTES de ela acabar (a troca de
    unidade, ou o "Sair" de outra aba) e termina DEPOIS, sem nada a gravar (a marca de uso é nova:
    `is_dirty` falso) mas com a rotação SUAVE de 3 h vencida — o ramo do núcleo que não olha
    `is_dirty`, regrava o sid velho com o `uid` e manda o cookie de um sid novo."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()

    def _sid(self):
        return self.opener.cookies["session_id"]

    def _atrasada_depois_de(self, acabar):
        store = odoo.http.root.session_store
        self._entrar(self.recep_12)
        self._escolher(self.u1)
        velho = self._sid()
        atrasada = store.get(velho)
        self.assertEqual(atrasada["gz_rc"]["u"], self.u1.id)
        atrasada["create_time"] = time.time() - odoo.http.SESSION_ROTATION_INTERVAL - 1
        acabar()
        original = store.get
        servida = []

        def get(sid):
            if sid == velho and not servida:
                servida.append(sid)
                return atrasada               # o que a requisição atrasada leu ANTES
            return original(sid)

        guardado = self.opener.cookies.copy()
        self.opener.cookies.set("session_id", velho, domain=HOST, path="/")
        try:
            with patch.object(store, "get", side_effect=get):
                resposta = self.url_open(AREA, allow_redirects=False)
        finally:
            self.opener.cookies = guardado
        self.assertTrue(servida, "a requisição atrasada não usou a sessão velha")
        self.assertEqual(resposta.status_code, 200, "a atrasada entrou como a recepcionista")
        self.assertNotIn("session_id=", resposta.headers.get("Set-Cookie", ""),
                         "a atrasada mandou cookie (da sessão velha ou de um sid novo dela)")
        self.assertIsNone(original(velho).get("uid"), "a sessão velha foi recriada no disco")
        return velho

    def test_rotacao_suave_nao_desfaz_a_troca_de_unidade(self):
        self._atrasada_depois_de(lambda: self._escolher(self.u2))
        self.assertEqual(odoo.http.root.session_store.get(self._sid())["gz_rc"]["u"], self.u2.id,
                         "a troca se desfez")

    def test_rotacao_suave_nao_ressuscita_a_sessao_do_sair(self):
        self._atrasada_depois_de(lambda: self._post(AREA + "/sair", {}))
        self.assertIsNone(odoo.http.root.session_store.get(self._sid()).get("uid"),
                          "o navegador voltou logado depois do Sair")


# ── item 8 (lado da área) + CD-14: o Editar contrato ───────────────────────
@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class Test0811RsegEditar(_R4, HttpCase):

    def _aditivo(self, vinculo):
        return self._pedido_do_vinculo(vinculo)._gz_termo_para_assinar()

    def test_editar_nao_leva_o_email_digitado(self):
        """BUG-03 (Q6): o e-mail digitado no Editar não vai ao aditivo, à parte nem ao signatário;
        assinado o aditivo, o cadastro continua com o e-mail de antes e nada sai para o digitado
        (nem a cópia assinada)."""
        self.env["ir.config_parameter"].sudo().set_param("gz_sign.copia_conclusao", "True")
        vinculo = self._contrato_aprovado().titular_vinculo_id
        titular = vinculo.paciente_id
        antigo = titular.email
        self.assertTrue(antigo)
        # O3T3A (D2): o número da casa muda sem termo; o nascimento ainda gera o aditivo
        _h, revisao, confirmacao = self._editar(vinculo, email="intruso@example.com",
                                                nascimento="1985-04-13")
        self.assertTrue(confirmacao, revisao.text[-1500:])
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        pedido = self._pedido_do_vinculo(vinculo)
        aditivo = self._aditivo(vinculo)
        self.assertNotIn("email", (aditivo.gz_aditivo_dados or {}).get("titular") or {})
        self.assertEqual(aditivo.parte_ids.filtered(lambda p: p.papel == "contratante").email,
                         antigo)
        signatario = aditivo.request_id.signatario_ids.filtered(lambda s: s.funcao != "copia")[:1]
        self.assertEqual(signatario.email, antigo)
        self._como_pessoa(trecho="corrigiu o seu contrato")
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        titular.invalidate_recordset()
        self.assertEqual(titular.email, antigo, "o aditivo gravou o e-mail digitado no cadastro")
        self.assertFalse(self.env["mail.mail"].sudo().search(
            [("email_to", "ilike", "intruso@example.com")]), "algo foi ao e-mail digitado")

    def test_so_o_email_nao_vira_aditivo(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _h, revisao, confirmacao = self._editar(vinculo, email="intruso@example.com")
        self.assertIsNone(confirmacao)
        self.assertIn("Nada mudou", revisao.text)

    def test_titular_sem_email_pede_o_motivo(self):
        """Sem e-mail no cadastro, o Editar pede o motivo (e não "Informe o seu e-mail")."""
        original = self._contrato_aprovado()
        vinculo = original.titular_vinculo_id
        contato_de_teste(vinculo.paciente_id, email=False)     # arranjo (a trava do contato)
        original.sudo().write({"t_email": False, "t_sem_email_motivo": False})
        _h, revisao, confirmacao = self._editar(vinculo, numero="121", email="novo@example.com")
        self.assertIsNone(confirmacao)
        self.assertIn("sem e-mail no cadastro: escreva por que", revisao.text)
        self.assertNotIn("Informe o seu e-mail", revisao.text)

    def test_editar_com_a_uc_antiga_sem_numeros(self):
        """CD-14 (a falha da linha de base do `test_r3_concorrencia`): a UC antiga do vínculo sem
        3 números ("UC-AD2G-…" do cenário) fazia o Editar recusar "Informe o número da UC" ao
        mudar só o número da casa."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET numero_identificacao = %s "
                            "WHERE id = %s", ("UC-AD2G-ab", vinculo.id))
        self.env.invalidate_all()
        _h, revisao, confirmacao = self._editar(vinculo, numero="121")
        self.assertNotIn("Informe o número da UC", revisao.text)
        self.assertTrue(confirmacao, revisao.text[-1500:])
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1500:])
        # O3T3A (D2): o número da casa muda sem termo — salva e volta à ficha da família
        self.assertIn("feito=dados_livres", confirmacao.headers.get("Location", ""))
        vinculo.paciente_id.invalidate_recordset()
        self.assertEqual(vinculo.paciente_id.street, "Rua das Flores, 121")

    def _aditivo_com_o_email_digitado(self, vinculo, resumo=None):
        """Editar (o nascimento; O3T3A: o número da casa não gera mais aditivo) → o aditivo em assinatura como a 19.0.6.13.0 o deixava: o e-mail
        digitado nos dados, nos rótulos e no resumo (`resumo`: o que vem antes da linha do e-mail;
        sem ele, o resumo de verdade), na parte contratante e no signatário do titular."""
        titular = vinculo.paciente_id
        _h, revisao, confirmacao = self._editar(vinculo, nascimento="1985-04-13")
        self.assertEqual(confirmacao.status_code, 303, revisao.text[-1500:])
        aditivo = self._aditivo(vinculo)
        dados = dict(aditivo.gz_aditivo_dados)
        dados["titular"] = dict(dados["titular"], email="intruso@example.com")
        dados["rotulos"] = list(dados.get("rotulos") or []) + ["e-mail"]
        resumo = (list(aditivo.gz_aditivo_resumo) if resumo is None else resumo) + [{
            "quem": "Titular", "rotulo": "E-mail", "antes": titular.email,
            "depois": "intruso@example.com"}]
        cr = self.env.cr
        cr.execute("UPDATE gz_contrato SET gz_aditivo_dados = %s::jsonb, "
                   "gz_aditivo_resumo = %s::jsonb WHERE id = %s",
                   (json.dumps(dados), json.dumps(resumo), aditivo.id))
        cr.execute("UPDATE gz_contrato_parte SET email = 'intruso@example.com' "
                   "WHERE contrato_id = %s AND papel = 'contratante'", (aditivo.id,))
        cr.execute("UPDATE gz_sign_signer SET email = 'intruso@example.com' "
                   "WHERE request_id = %s AND partner_id = %s", (aditivo.request_id.id, titular.id))
        self.env.invalidate_all()
        return aditivo

    def test_novo_termo_do_aditivo_sem_o_email(self):
        """O "Gerar novo termo" do aditivo recusado (`_gz_rc_garantir_aditivo`): o termo refeito
        leva as mesmas mudanças MENOS o e-mail digitado (dados, rótulos e resumo); a parte do termo
        novo é a do cadastro."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        titular = vinculo.paciente_id
        aditivo = self._aditivo_com_o_email_digitado(vinculo)
        pedido = self._pedido_do_vinculo(vinculo)
        aditivo._gz_interno().write({"estado": "recusado"})
        self.env.invalidate_all()
        with mute_logger(*SILENCIO):
            novos = pedido.sudo()._gz_novo_termo()
        novo = novos.filtered(lambda c: c.efeito == "aditivo")
        self.assertTrue(novo and novo != aditivo, "o aditivo não nasceu de novo")
        self.assertNotIn("email", novo.gz_aditivo_dados["titular"])
        self.assertEqual(novo.gz_aditivo_dados["titular"]["data_nascimento"],
                         aditivo.gz_aditivo_dados["titular"]["data_nascimento"])
        self.assertNotIn("e-mail", novo.gz_aditivo_dados["rotulos"])
        self.assertFalse([m for m in novo.gz_aditivo_resumo if m.get("rotulo") == "E-mail"])
        self.assertTrue(novo.gz_aditivo_resumo, "o resto do resumo fica")
        self.assertEqual(novo.parte_ids.filtered(lambda p: p.papel == "contratante").email,
                         titular.email)

    def test_migracao_decide_o_so_email_pelos_dados(self):
        """A migração decide "só trocava o e-mail" pelos DADOS que sobram, não pelo resumo: com o
        resumo só da linha do e-mail (resumo antigo) e o número da casa nos dados, o aditivo NÃO é
        "só e-mail" — nada de "pode ser cancelado" (o efeito muda o endereço)."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        aditivo = self._aditivo_com_o_email_digitado(vinculo, resumo=[])
        from ..models.migracao_0811 import email_fora_dos_aditivos   # (na base: não existe)
        saida = email_fora_dos_aditivos(self.env)
        self.assertEqual(saida["so_email"], 0)
        self.env.invalidate_all()
        self.assertEqual(set(aditivo.gz_aditivo_dados["titular"]), {"data_nascimento"})
        self.assertNotIn("e-mail", aditivo.gz_aditivo_dados["rotulos"])
        self.assertEqual(aditivo.gz_aditivo_resumo, [])
        self.assertFalse(any("pode ser cancelado" in (m.body or "") for m in aditivo.message_ids))
        self.assertTrue(aditivo.activity_ids.filtered(
            lambda a: "Atualizar contato" in (a.summary or "")))

    def test_migracao_tira_o_email_dos_aditivos_nao_assinados(self):
        """A migração 19.0.6.14.0 (BUG-03 passo 4): o aditivo em assinatura com o e-mail digitado
        (o que a 19.0.6.13.0 deixava) perde a chave nos dados e no resumo; a parte e o signatário
        voltam ao e-mail do cadastro; nota e atividade "chame para o Atualizar contato"."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        titular = vinculo.paciente_id
        aditivo = self._aditivo_com_o_email_digitado(vinculo)
        from ..models.migracao_0811 import email_fora_dos_aditivos   # (na base: não existe)
        saida = email_fora_dos_aditivos(self.env)
        self.assertGreaterEqual(saida["antes"], 1)
        self.assertEqual(saida["depois"], 0)
        self.assertGreaterEqual(saida["partes"], 1)
        self.assertGreaterEqual(saida["signatarios"], 1)
        self.env.invalidate_all()
        self.assertNotIn("email", aditivo.gz_aditivo_dados["titular"])
        self.assertIn("data_nascimento", aditivo.gz_aditivo_dados["titular"],
                      "o resto do aditivo fica")
        self.assertNotIn("e-mail", aditivo.gz_aditivo_dados["rotulos"])
        self.assertFalse([m for m in aditivo.gz_aditivo_resumo if m.get("rotulo") == "E-mail"])
        self.assertEqual(aditivo.parte_ids.filtered(lambda p: p.papel == "contratante").email,
                         titular.email)
        signatario = aditivo.request_id.signatario_ids.filtered(
            lambda s: s.partner_id == titular)[:1]
        self.assertEqual(signatario.email, titular.email)
        self.assertTrue(aditivo.activity_ids.filtered(
            lambda a: "Atualizar contato" in (a.summary or "")))
        # rodar de novo não acha mais nada
        self.assertEqual(email_fora_dos_aditivos(self.env)["antes"], 0)

    def test_migracao_so_email_titular_sem_email_e_assinados(self):
        """Os ramos da migração: o aditivo que SÓ trocava o e-mail (sem a chave e sem o rótulo, e
        a nota "pode ser cancelado"); o titular sem e-mail no cadastro (parte e signatário ficam
        sem e-mail); o aditivo já ASSINADO com e-mail só é contado (não muda)."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        titular = vinculo.paciente_id
        _h, revisao, confirmacao = self._editar(vinculo, nascimento="1985-04-13")
        self.assertEqual(confirmacao.status_code, 303, revisao.text[-1500:])
        aditivo = self._aditivo(vinculo)
        cr = self.env.cr
        dados = {"titular": {"email": "intruso@example.com"}, "dependentes": {},
                 "rotulos": ["e-mail"]}
        resumo = [{"quem": "Titular", "rotulo": "E-mail", "antes": titular.email,
                   "depois": "intruso@example.com"}]
        cr.execute("UPDATE gz_contrato SET gz_aditivo_dados = %s::jsonb, "
                   "gz_aditivo_resumo = %s::jsonb WHERE id = %s",
                   (json.dumps(dados), json.dumps(resumo), aditivo.id))
        cr.execute("UPDATE gz_contrato_parte SET email = 'intruso@example.com' "
                   "WHERE contrato_id = %s AND papel = 'contratante'", (aditivo.id,))
        cr.execute("UPDATE gz_sign_signer SET email = 'intruso@example.com' "
                   "WHERE request_id = %s AND partner_id = %s", (aditivo.request_id.id, titular.id))
        cr.execute("UPDATE res_partner SET email = NULL WHERE id = %s", (titular.id,))
        # um termo JÁ ASSINADO com o e-mail nos dados (o retrato do aditivo antigo assinado: o
        # efeito já gravou — a migração só conta)
        cr.execute("SELECT count(*) FROM gz_contrato WHERE estado = 'assinado' "
                   "AND (gz_aditivo_dados -> 'titular') ? 'email'")
        assinados_antes = cr.fetchone()[0]
        original = self.env["gz.recepcao.editar"]._gz_contrato_assinado(vinculo)
        cr.execute("UPDATE gz_contrato SET gz_aditivo_dados = %s::jsonb WHERE id = %s",
                   (json.dumps({"titular": {"email": "antigo@example.com"}}), original.id))
        self.env.invalidate_all()
        from ..models.migracao_0811 import email_fora_dos_aditivos   # (na base: não existe)
        saida = email_fora_dos_aditivos(self.env)
        self.assertEqual(saida["so_email"], 1)
        self.assertEqual(saida["assinados_com_email"], assinados_antes + 1)
        self.env.invalidate_all()
        self.assertEqual(aditivo.gz_aditivo_dados["titular"], {})
        self.assertEqual(aditivo.gz_aditivo_dados["rotulos"], [])
        self.assertEqual(aditivo.gz_aditivo_resumo, [])
        self.assertFalse(aditivo.parte_ids.filtered(lambda p: p.papel == "contratante").email)
        self.assertFalse(aditivo.request_id.signatario_ids.filtered(
            lambda s: s.partner_id == titular)[:1].email)
        self.assertTrue(any("pode ser cancelado" in (m.body or "") for m in aditivo.message_ids))
        self.assertEqual(original.gz_aditivo_dados, {"titular": {"email": "antigo@example.com"}},
                         "o assinado não muda")


# ── O8: quem preencheu não aprova o celular compartilhado ou recém-trocado ──
@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class Test0811RsegO8(_R3, HttpCase):

    TEXTO = "outra pessoa da recepção confere e aprova"

    def test_celular_compartilhado_outra_pessoa_aprova(self):
        pedido = self._cadastro_assinado()
        self.env["res.partner"].create({"name": "Outra Pessoa do Mesmo Celular", "phone": CELULAR})
        self.assertIn(self.TEXTO, self.url_open(AREA + "/pedido/%d" % pedido.id).text)
        resposta = self._aprovar_na_area(pedido)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(self.TEXTO, resposta.text)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "pendente")
        self._como(self.recep2)
        self.assertIn("aviso=aprovado", self._aprovar_na_area(pedido).headers.get("Location", ""))

    def test_celular_trocado_ha_pouco_outra_pessoa_aprova(self):
        pedido = self._cadastro_assinado()
        pedido.sudo().troca_confirmada_em = fields.Datetime.now() - timedelta(days=2)
        resposta = self._aprovar_na_area(pedido)
        self.assertIn(self.TEXTO, resposta.text)
        self.assertIn("trocado há menos de 7 dias", resposta.text)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "pendente")
        # passados os 7 dias, a mesma pessoa aprova (e fica anotado, como antes: R2-M1)
        pedido.sudo().troca_confirmada_em = fields.Datetime.now() - timedelta(days=8)
        self.assertIn("aviso=aprovado", self._aprovar_na_area(pedido).headers.get("Location", ""))
        self.assertTrue(pedido.gz_rc_mesma_pessoa)


# ── CD-14 nº 2: o prazo da desistência no dia da UNIDADE ───────────────────
@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class Test0811RsegDesistencia(_R4, HttpCase):

    def test_prazo_da_desistencia_no_dia_da_unidade(self):
        """Uma recepcionista sem fuso (UTC), às 22h30 de Brasília: o `context_today` já é o dia
        seguinte, e o prazo da tarefa do gestor saía um dia depois. O prazo conta do dia DA
        UNIDADE (`_gz_hoje`)."""
        self._contrato_aprovado()
        self.recep.sudo().tz = False
        alvo = datetime.combine(fields.Date.today() + timedelta(days=1), hora(1, 30))  # 22h30 BRT
        Desistencia = self.env(user=self.recep, context={}, su=True)["gz.recepcao.desistencia"]
        with freeze_time(alvo):
            previa = Desistencia._gz_previa(self.unidade, CPF, canal="telefone")
            self.assertFalse(previa["erro"], previa)
            self.assertTrue(previa["dentro"])
            registro = Desistencia._gz_criar(self.unidade, previa)
            dia_da_unidade = self.unidade._gz_hoje()
        self.assertEqual(dia_da_unidade + timedelta(days=1), alvo.date(),
                         "o cenário é 22h30 em Brasília (o dia UTC já virou)")
        tarefa = registro.activity_ids.filtered(lambda a: a.user_id == self.gestor)
        self.assertEqual(tarefa.date_deadline, dia_da_unidade + timedelta(days=1))
