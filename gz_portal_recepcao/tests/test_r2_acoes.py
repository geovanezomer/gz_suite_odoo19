# -*- coding: utf-8 -*-
"""Os atos do R2 pela rota de verdade (HTTP, com o token do formulário e o código de ato): aprovar
com o checklist, a UC digitada e a versão vista; "Algo não confere…" (nova foto, não aprovar M1–M5,
"Não fui eu"); reenviar; capturar no balcão (H1); Ligar; nota na gaveta; WhatsApp; 2ª via; e a
segurança de cada ato (outra unidade, sem o grupo, sem o token, `call_kw`, R1-B1).

Vermelhos contra `pr1`: nenhuma destas rotas existe (404 do Odoo / página neutra) e a recepcionista
grava o próprio nome por RPC (R1-B1)."""
import re
from datetime import timedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, tagged
from odoo.tests.common import JsonRpcException

from .comum import AREA, CenarioRecepcao, jpeg

ACESSO = "odoo.exceptions.AccessError"


@tagged("post_install", "-at_install", "gz_up_fr2", "gz_portal_recepcao")
class TestR2Acoes(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()
        for empresa in cls.unidades:
            empresa.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
            empresa._gz_adesao_mensagens_garantir()

    def setUp(self):
        super().setUp()
        # os pedidos de verdade chegam à conferência com o primeiro envio carimbado (Resolvidos
        # mostra o encerrado só se chegou a ser enviado)
        for dados in self.dados.values():
            for chave in ("conferir", "conferir_cadastro", "documentos", "ligar"):
                dados[chave].sudo().primeiro_envio_em = dados[chave].enviada_em
            # o cenário do R1 usa o contato de outro titular no cadastro novo: o nome confere
            cadastro = dados["conferir_cadastro"].sudo()
            cadastro.titular_id.name = cadastro.t_nome
        self.recep1 = self.recep[self.u1.id]
        self.d1 = self.dados[self.u1.id]
        self.cad = self.d1["conferir_cadastro"]
        self.inc = self.d1["conferir"]
        self._entrar(self.recep1)

    def _log(self, ato, pedido=None):
        dominio = [("usuario_id", "=", self.recep1.id), ("ato", "=", ato)]
        if pedido:
            dominio.append(("pedido_id", "=", pedido.id))
        return self.env["gz.recepcao.log"].search(dominio)

    def _pagina(self, pedido):
        return AREA + "/pedido/%d" % pedido.id

    def _aprovar(self, pedido, respostas=None, **kw):
        return self._ato(self._pagina(pedido) + "/aprovar",
                         respostas if respostas is not None else self._checklist_ok(pedido),
                         self._pagina(pedido), **kw)

    def _envios(self, pedido, momento):
        return pedido.envio_ids.filtered(lambda e: e.momento == momento)

    # ── aprovar ─────────────────────────────────────────────────────────
    def test_aprovar_cadastro_com_checklist_uc_e_versao(self):
        html = self.url_open(self._pagina(self.cad)).text
        self.assertIn("Confere", html)
        self.assertIn("Não confere", html)
        # V4 (dono, 09/11 após 20:15): a UC digitada inteira na ficha E os 4 números redigitados
        self.assertIn("A UC digitada confere com a conta de luz", html)
        self.assertIn("Digite os 4 últimos números da UC", html)
        self.assertIn('name="uc4"', html)
        self.assertNotIn('checked="checked"', html.split('class="gz-checklist"')[1].split("</ol>")[0],
                         "nada vem marcado")
        resposta = self._aprovar(self.cad)
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.assertIn("aviso=aprovado", resposta.headers["Location"])
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "concluida")
        self.assertTrue(self.cad.gz_rc_versao_aprovada)
        notas = self.cad.message_ids.mapped("body")
        self.assertTrue(any("aprovado por Rosana Recepção ALF" in (n or "") for n in notas), notas)
        self.assertTrue(any("Conferido na Gestão de Contratos" in (n or "") for n in notas))
        autores = self.cad.message_ids.filtered(lambda m: "aprovado por" in (m.body or "")).author_id
        self.assertEqual(autores, self.recep1.partner_id)
        self.assertTrue(self._envios(self.cad, "aprovado"), "o aprovado vai pela fila")
        self.assertEqual(len(self._log("aprovou", self.cad)), 1)
        # a página seguinte mostra o aviso
        # FR8: "Aprovar e abrir o próximo" — o aviso curto com o número do aprovado
        self.assertIn("%s aprovado" % self.cad.name,
                      self.url_open(resposta.headers["Location"]).text)

    def test_aprovar_recusa_sem_tudo_confere_e_uc_errada(self):
        respostas = self._checklist_ok(self.cad)
        respostas["c3"] = "nao"
        html = self._aprovar(self.cad, respostas).text
        self.assertIn("Confere", html)
        self.assertIn("em todos os itens do checklist", html)
        respostas = self._checklist_ok(self.cad)
        respostas.pop("c6")
        self.assertIn("em todos os itens", self._aprovar(self.cad, respostas).text)
        # V4 (dono, 09/11 após 20:15): os 4 números redigitados que não batem recusam — sem
        # registro próprio nem trava (a das "5 UCs erradas" não volta)
        respostas = self._checklist_ok(self.cad)
        respostas["uc4"] = "0000"
        self.assertIn("não batem com a UC do cadastro", self._aprovar(self.cad, respostas).text)
        respostas["uc4"] = "12"
        self.assertIn("Digite os 4 últimos números da UC", self._aprovar(self.cad, respostas).text)
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "pendente")
        self.assertFalse(self._log("aprovou"))
        self.assertFalse(self._log("uc_nao_confere", self.cad))

    def test_a_recusa_da_regra_aparece_sem_mascara(self):
        """A recusa do `action_aprovar` (o nome do pré-cadastro diverge do cadastro do CPF) chega à
        recepcionista com o CPF INTEIRO (dono, V5 10/11: "não podemos mascarar nada no sistema")."""
        self.cad.titular_id.sudo().name = "Outra Pessoa Qualquer"
        html = self._aprovar(self.cad).text
        erros = self._erros(html)
        self.assertTrue(erros)
        # V5 (dono, 10/11): a recusa também mostra o CPF inteiro, sem "•••"
        texto = " ".join(map(str, erros))
        self.assertIn(re.sub(r"\D", "", self.cad.cpf), re.sub(r"\D", "", texto))
        self.assertNotIn("•••", texto)
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "pendente")

    def test_aprovar_recusa_quando_o_pedido_mudou_depois_de_aberto(self):
        csrf, ato, versao = self._form(self._pagina(self.cad))
        # o associado corrigiu o número da casa pelo link enquanto a ficha estava aberta
        self.cad.sudo().write({"t_numero": "121"})
        resposta = self.url_open(self._pagina(self.cad) + "/aprovar", data=dict(
            self._checklist_ok(self.cad), csrf_token=csrf, ato=ato, versao=versao),
            allow_redirects=False)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("O pedido mudou desde que você abriu", resposta.text)
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "pendente")
        # aberto de novo, a versão nova vale
        self.assertEqual(self._aprovar(self.cad).status_code, 303)

    def test_duplo_clique_nao_aprova_duas_vezes(self):
        csrf, ato, versao = self._form(self._pagina(self.cad))
        dados = dict(self._checklist_ok(self.cad), csrf_token=csrf, ato=ato, versao=versao)
        primeira = self.url_open(self._pagina(self.cad) + "/aprovar", data=dados,
                                 allow_redirects=False)
        self.assertEqual(primeira.status_code, 303, self._erros(primeira.text))
        segunda = self.url_open(self._pagina(self.cad) + "/aprovar", data=dados,
                                allow_redirects=False)
        self.assertIn("aviso=aprovado", primeira.headers["Location"])
        # o pedido já saiu da conferência: a 2ª não acha o pedido aberto (página neutra) ou
        # responde "repetido" — nunca aprova de novo
        self.assertIn(segunda.status_code, (303, 404))
        self.assertEqual(len(self._log("aprovou", self.cad)), 1)
        self.assertEqual(len(self._envios(self.cad, "aprovado")), 1)

    def test_codigo_de_ato_repetido_num_ato_que_nao_fecha_o_pedido(self):
        """A nota (o pedido continua aberto): o mesmo código duas vezes = uma nota só."""
        pagina = AREA + "/pedido/%d/historico" % self.inc.id
        csrf, ato, _v = self._form(pagina)
        dados = {"csrf_token": csrf, "ato": ato, "texto": "Disse que traz amanhã."}
        for _vez in range(2):
            self.url_open(AREA + "/pedido/%d/nota" % self.inc.id, data=dados, allow_redirects=False)
        notas = self.inc.message_ids.filtered(lambda m: "Disse que traz amanhã." in (m.body or ""))
        self.assertEqual(len(notas), 1)

    def test_aprovar_inclusao_com_o_checklist(self):
        html = self.url_open(self._pagina(self.inc)).text
        # 2611b (dono, 02/11): um item só — nomes e nascimentos (a relação não se confere)
        self.assertIn("Conferi com atenção o nome, a idade e o CPF de cada dependente", html)
        self.assertNotIn("A UC digitada confere", html)
        self.assertIn("aviso=aprovado", self._aprovar(self.inc).headers["Location"])
        self.inc.invalidate_recordset()
        self.assertEqual(self.inc.estado, "concluida")
        self.assertTrue(self.inc.vinculo_ids.filtered("ativo"))

    def test_cinco_unidades_cada_recepcionista_aprova_a_sua(self):
        for empresa in self.unidades:
            with self.subTest(unidade=empresa.name):
                self._entrar(self.recep[empresa.id])
                pedido = self.dados[empresa.id]["conferir"]
                self.assertEqual(self._aprovar(pedido).status_code, 303)
                pedido.invalidate_recordset()
                self.assertEqual(pedido.estado, "concluida")

    # ── "Algo não confere…" ─────────────────────────────────────────────
    def test_algo_nao_confere_mostra_as_cinco_saidas(self):
        html = self.url_open(self._pagina(self.cad) + "/algo").text
        for texto in ("Uma foto está ruim ou cortada", "o associado está aqui",
                      "o associado não está aqui", "O pedido não pode ser aprovado",
                      "O associado diz que não fez este pedido"):
            self.assertIn(texto, html)
        # FR3: Corrigir e Devolver ligados (no R2 eram "em breve")
        self.assertNotIn("em breve", html)
        self.assertIn("/pedido/%d/corrigir" % self.cad.id, html)
        self.assertIn("/pedido/%d/devolver" % self.cad.id, html)

    def test_pedir_nova_foto_nao_refaz_o_termo(self):
        termos = self.cad._gz_termos_todos()
        html = self.url_open(self._pagina(self.cad) + "/foto_nova").text
        self.assertIn("Não precisa refazer o termo", html)
        self.assertIn("Mensagem que o associado recebe", html)
        self.assertNotIn("/adesao/documentos", html, "a prévia nunca cria nem mostra link")
        resposta = self._ato(self._pagina(self.cad) + "/foto_nova",
                             {"foto_conta": "1", "observacao": "A foto está cortada."},
                             self._pagina(self.cad) + "/foto_nova")
        self.assertIn("aviso=foto_pedida", resposta.headers["Location"])
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.docs_pedidos, "foto_conta")
        self.assertTrue(self.cad.documentos_pendentes)
        self.assertEqual(self.cad._gz_termos_todos(), termos)
        envio = self._envios(self.cad, "documento_pedido")
        self.assertEqual(len(envio), 1)
        self.assertEqual(envio.contexto.get("observacao"), "A foto está cortada.")
        # FR15: já assinado → fica em "Para conferir" (Falta: …), não em "Esperando"
        consulta = self.env["gz.recepcao.consulta"]
        self.assertIn(self.cad, self.env["gz.clinica.adesao"].search(
            consulta._gz_dominio_aba(self.u1, "conferir")))
        self.assertNotIn(self.cad, self.env["gz.clinica.adesao"].search(
            consulta._gz_dominio_aba(self.u1, "esperando")))
        # sem marcar nada
        resposta = self._ato(self._pagina(self.cad) + "/foto_nova", {},
                             self._pagina(self.cad) + "/foto_nova")
        self.assertIn("Escolha qual foto", resposta.text)

    def test_nao_aprovar_m1_recusa_com_o_motivo_na_fila(self):
        html = self.url_open(self._pagina(self.cad) + "/nao_aprovar").text
        self.assertIn("Conta de luz em nome de outra pessoa", html)
        self.assertIn("A conta de luz precisa estar no nome de quem assina o convênio", html)
        resposta = self._ato(self._pagina(self.cad) + "/nao_aprovar", {"motivo": "M1"},
                             self._pagina(self.cad) + "/nao_aprovar")
        self.assertIn("aviso=nao_aprovado", resposta.headers["Location"])
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "cancelada")
        envio = self._envios(self.cad, "recusado")
        self.assertEqual(len(envio), 1)
        self.assertIn("A conta de luz precisa estar no nome", envio.contexto["motivo"])
        self.assertEqual(self._log("nao_aprovou", self.cad).campo, "M1")
        resolvidos = self.url_open(AREA + "?aba=resolvidos").text
        self.assertIn("Não aprovado por Rosana", resolvidos)

    def test_nao_aprovar_m3_encerra_e_m5_exige_o_texto(self):
        pagina = self._pagina(self.inc) + "/nao_aprovar"
        resposta = self._ato(pagina, {"motivo": "M5", "texto": "curto"}, pagina)
        self.assertIn("pelo menos 10 letras", resposta.text)
        resposta = self._ato(pagina, {"motivo": "M3"}, pagina)
        self.assertEqual(resposta.status_code, 303)
        self.inc.invalidate_recordset()
        self.assertEqual(self.inc.estado, "cancelada")
        self.assertTrue(self._envios(self.inc, "cancelado"))
        self.assertFalse(self._envios(self.inc, "recusado"))

    def test_nao_fui_eu_bloqueia_avisa_o_gestor_e_nao_manda_nada(self):
        gestor = self.env["res.users"].create({
            "name": "Gestor ALF", "login": "gestor_alf_r2", "company_id": self.u1.id,
            "company_ids": [(6, 0, self.u1.ids)],
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id,
                                  self.env.ref("gz_clinica.group_gestor").id])]})
        self.u1.gz_adesao_responsavel_ids = [(6, 0, gestor.ids)]
        antes = self.cad.envio_ids
        resposta = self._ato(self._pagina(self.cad) + "/nao_fui_eu", {},
                             self._pagina(self.cad) + "/nao_fui_eu")
        self.assertIn("aviso=bloqueado", resposta.headers["Location"])
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "cancelada")
        self.assertEqual(self.cad.gz_rc_suspeita_por_id, self.recep1)
        self.assertTrue(self.cad.gz_rc_suspeita_em)
        novos = self.cad.envio_ids - antes
        self.assertFalse(novos.filtered(lambda e: e.destinatario == "solicitante"
                                        and e.estado not in ("cancelado", "descartado")),
                         "nenhuma mensagem ao número do pedido")
        atividade = self.cad.activity_ids.filtered(lambda a: "Não fui eu" in (a.summary or ""))
        self.assertEqual(atividade.user_id, gestor)
        self.assertIn("NENHUMA mensagem automática", atividade.note)
        self.assertIn("termo assinado", atividade.note)
        resolvidos = self.url_open(AREA + "?aba=resolvidos").text
        self.assertIn("não fui eu", resolvidos)
        self.assertIn("gestor avisado", resolvidos)

    # ── Esperando: reenviar e capturar ──────────────────────────────────
    def test_reenviar_o_link_das_fotos_com_teto_de_10_minutos(self):
        pedido = self.d1["documentos"]
        html = self.url_open(AREA + "?aba=esperando").text
        self.assertRegex(html, r"Próximo lembrete automático|Sem lembrete")
        resposta = self._ato(AREA + "/pedido/%d/reenviar" % pedido.id, {}, AREA + "?aba=esperando")
        self.assertIn("aviso=reenviado", resposta.headers["Location"])
        self.assertTrue(self._envios(pedido, "documentos_faltam"))
        self.assertTrue(pedido.message_ids.filtered(
            lambda m: "reenviou pela Gestão de Contratos o link para mandar as fotos" in (m.body or "")))
        resposta = self._ato(AREA + "/pedido/%d/reenviar" % pedido.id, {}, AREA + "?aba=esperando")
        self.assertIn("há menos de 10 minutos", resposta.text)
        self.assertEqual(len(self._log("reenviou", pedido)), 1)

    def test_capturar_no_balcao_grava_a_foto_com_a_autora(self):
        pedido = self.d1["documentos"]
        pagina = AREA + "/pedido/%d/capturar" % pedido.id
        resposta = self.url_open(pagina)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("camera=(self)", resposta.headers["Permissions-Policy"])
        csrf, ato, _v = self._form(pagina)
        import base64
        resposta = self.url_open(pagina, data={"csrf_token": csrf, "ato": ato, "campo": "foto_conta"},
                                 files={"arquivo": ("conta.jpg", base64.b64decode(jpeg()), "image/jpeg")},
                                 allow_redirects=False)
        self.assertIn("aviso=capturado", resposta.headers["Location"])
        pedido.invalidate_recordset()
        self.assertTrue(pedido.foto_conta)
        nota = pedido.message_ids.filtered(lambda m: "Capturado no balcão por" in (m.body or ""))
        self.assertEqual(nota.author_id, self.recep1.partner_id)
        self.assertEqual(self._log("capturou", pedido).campo, "foto_conta")
        # a outra página da área continua sem câmera
        self.assertIn("camera=()", self.url_open(AREA).headers["Permissions-Policy"])

    def test_capturar_pelo_rpc_continua_recusado(self):
        pedido = self.d1["documentos"]
        self.authenticate(self.recep1.login, self.recep1.login + "x" * (8 - len(self.recep1.login)))
        with self.assertRaises(JsonRpcException) as erro:
            self.make_jsonrpc_request("/web/dataset/call_kw/gz.clinica.adesao/gz_capturar_foto", {
                "model": "gz.clinica.adesao", "method": "gz_capturar_foto",
                "args": [[pedido.id], "foto_conta", jpeg().decode()],
                "kwargs": {"context": {"gz_rc_captura": True}}})
        self.assertEqual(erro.exception.args[0], ACESSO)
        # nem com a marca no contexto e em sudo de outro usuário: a marca é do servidor
        self.assertFalse(pedido.with_user(self.recep1).sudo().with_context(
            gz_rc_captura=True)._gz_pode_capturar())

    # ── Ligar ──────────────────────────────────────────────────────────
    def test_ligar_atendeu_nao_atendeu_numero_errado(self):
        pedido = self.d1["ligar"]
        numero = re.sub(r"\D", "", pedido._gz_destino_whatsapp())[-8:]
        lista = self.url_open(AREA + "?aba=ligar").text
        self.assertIn("Nenhuma tentativa ainda", lista)
        # FR6 (dono, 24/10): o celular inteiro já na lista ("nunca mascarado")
        self.assertIn(numero, re.sub(r"\D", "", lista))
        tela = self._post(AREA + "/pedido/%d/telefone" % pedido.id, {}, pagina=AREA + "?aba=ligar")
        self.assertIn(numero[-4:], tela.text)
        self.assertIn("tel:+55", tela.text)
        self.assertTrue(self._log("viu_telefone", pedido))
        resposta = self._ato(AREA + "/pedido/%d/ligacao" % pedido.id, {"resultado": "nao_atendeu"},
                             AREA + "/pedido/%d" % pedido.id)
        self.assertIn("aviso=ligacao", resposta.headers["Location"])
        # FR8: "Não atendeu, nova tentativa amanhã" — sai de "Ligar" até amanhã
        pedido.invalidate_recordset()
        self.assertEqual(pedido.gz_rc_ligar_depois, self.u1._gz_hoje() + timedelta(days=1))
        self.assertNotIn(pedido.name, self.url_open(AREA + "?aba=ligar").text)
        self.assertIn("1 tentativa: não atendeu", self.env["gz.recepcao.consulta"]._gz_tentativas(
            pedido))
        pedido.sudo().write({"gz_rc_ligar_depois": False})
        self._ato(AREA + "/pedido/%d/ligacao" % pedido.id, {"resultado": "fechou", "reenviar": "nao"},
                  AREA + "/pedido/%d" % pedido.id)
        pedido.invalidate_recordset()
        self.assertFalse(pedido.aviso_falhou)
        self.assertNotIn(pedido.name, self.url_open(AREA + "?aba=ligar").text)
        notas = pedido.message_ids.filtered(lambda m: "Ligação registrada por" in (m.body or ""))
        self.assertEqual(len(notas), 2)
        self.assertEqual(notas.author_id, self.recep1.partner_id)
        # fora da lista, o resultado é recusado
        resposta = self._ato(AREA + "/pedido/%d/ligacao" % pedido.id,
                             {"resultado": "fechou", "reenviar": "nao"},
                             AREA + "/pedido/%d/historico" % pedido.id)
        self.assertIn("já saiu da lista de ligações", resposta.text)

    def test_numero_errado_tira_da_lista_e_orienta(self):
        """Obra 0811 (item 13, PRD H1): além de sair da lista, o número fica BLOQUEADO e a nota
        orienta a atualizar o contato (era: "troca de celular é presencial", e nada bloqueava)."""
        pedido = self.d1["ligar"]
        resposta = self._ato(AREA + "/pedido/%d/ligacao" % pedido.id,
                             {"resultado": "numero_errado"}, AREA + "/pedido/%d" % pedido.id)
        self.assertIn("aviso=numero_errado", resposta.headers["Location"])
        pedido.invalidate_recordset()
        self.assertFalse(pedido.aviso_falhou)
        self.assertTrue(pedido._gz_numero_bloqueado())
        self.assertTrue(pedido.message_ids.filtered(
            lambda m: "Nada mais vai para este número" in (m.body or "")))

    # ── nota, WhatsApp, 2ª via ─────────────────────────────────────────
    def test_nota_na_gaveta_com_a_autora_sem_notificar(self):
        pagina = AREA + "/pedido/%d/historico" % self.inc.id
        html = self.url_open(pagina + "?fragmento=1").text
        self.assertIn("Nova nota", html)
        csrf, ato, _v = self._form(pagina)
        resposta = self.url_open(AREA + "/pedido/%d/nota" % self.inc.id, data={
            "csrf_token": csrf, "ato": ato, "texto": "Disse que traz a conta nova amanhã.",
            "fragmento": "1"})
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Disse que traz a conta nova amanhã.", resposta.text)
        self.assertIn("Nota · Rosana", resposta.text)
        nota = self.inc.message_ids.filtered(lambda m: "conta nova amanhã" in (m.body or ""))
        self.assertEqual(nota.author_id, self.recep1.partner_id)
        self.assertEqual(nota.message_type, "comment")
        self.assertTrue(nota.is_internal)
        self.assertFalse(nota.notification_ids)
        # vazia não grava; resolvido da unidade também recebe nota
        csrf, ato, _v = self._form(pagina)
        resposta = self.url_open(AREA + "/pedido/%d/nota" % self.inc.id, data={
            "csrf_token": csrf, "ato": ato, "texto": "  ​ ", "fragmento": "1"})
        self.assertIn("Escreva a nota", resposta.text)
        resolvido = self.d1["resolvido"]
        resposta = self._ato(AREA + "/pedido/%d/nota" % resolvido.id, {"texto": "Pediu cópia."},
                             AREA + "/pedido/%d/historico" % resolvido.id)
        self.assertEqual(resposta.status_code, 303)

    def test_whatsapp_registra_e_redireciona_sem_numero_na_pagina(self):
        pedido = self.inc
        numero = re.sub(r"\D", "", pedido._gz_destino_whatsapp())
        html = self.url_open(self._pagina(pedido)).text
        self.assertIn("Conversar no WhatsApp", html)
        # FR6 (dono, 24/10): a ficha mostra o celular inteiro; o botão continua sem o número no
        # formulário (o servidor monta o link)
        self.assertNotIn('value="%s"' % numero, html)
        resposta = self._post(self._pagina(pedido) + "/whatsapp", {}, pagina=self._pagina(pedido))
        self.assertEqual(resposta.status_code, 303)
        destino = resposta.headers["Location"]
        self.assertTrue(destino.startswith("https://wa.me/55"), destino)
        self.assertIn(numero[-8:], destino)
        self.assertIn("aqui%20%C3%A9%20da%20recep%C3%A7%C3%A3o%20da%20Convsul%20ALF", destino)
        self.assertIn(pedido.name.replace("/", "%2F"), destino)
        self.assertTrue(self._log("whatsapp", pedido))
        # o texto é da unidade
        self.u1.gz_rc_whatsapp_texto = "Oi {nome}, recepção {unidade} ({pedido})."
        destino = self._post(self._pagina(pedido) + "/whatsapp", {},
                             pagina=self._pagina(pedido)).headers["Location"]
        self.assertIn("Oi%20Titular", destino)

    def test_segunda_via_do_contrato_com_trilha(self):
        resolvido = self.d1["resolvido"]
        lista = self.url_open(AREA + "?aba=resolvidos").text
        self.assertIn("Baixar contrato (PDF)", lista)
        resposta = self.url_open(AREA + "/pedido/%d/contrato" % resolvido.id)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.headers["Content-Type"], "application/pdf")
        self.assertIn("attachment", resposta.headers["Content-Disposition"])
        self.assertEqual(resposta.headers["Cache-Control"], "no-store, max-age=0")
        termo = resolvido._gz_termos_todos().filtered(lambda t: t.estado == "assinado")[-1:]
        self.assertEqual(resposta.content, self.pdfs[termo.id])
        self.assertIn("2ª via", " ".join(termo.request_id.sudo().log_ids.mapped("notas")))
        self.assertTrue(self._log("baixou_contrato", resolvido))

    # ── segurança de cada ato ──────────────────────────────────────────
    def test_cada_ato_fora_da_unidade_e_sem_grupo_recebe_o_mesmo_404(self):
        outro = self.dados[self.u2.id]["conferir_cadastro"]
        rotas = [("aprovar", self._checklist_ok(outro)), ("foto_nova", {"foto_conta": "1"}),
                 ("nao_aprovar", {"motivo": "M1"}), ("nao_fui_eu", {}), ("reenviar", {}),
                 ("capturar", {"campo": "foto_conta"}), ("ligacao", {"resultado": "atendeu"}),
                 ("telefone", {}), ("nota", {"texto": "x"}), ("whatsapp", {})]
        corpos = set()
        for usuario in (self.recep1, self.portal_sem_grupo):
            self._entrar(usuario)
            for rota, dados in rotas:
                with self.subTest(usuario=usuario.login, rota=rota):
                    csrf = self._csrf(self.url_open("/web/login").text) \
                        if usuario == self.portal_sem_grupo else self._form(AREA)[0]
                    resposta = self.url_open(AREA + "/pedido/%d/%s" % (outro.id, rota),
                                             data=dict(dados, csrf_token=csrf, ato="A" * 24),
                                             allow_redirects=False)
                    self.assertEqual(resposta.status_code, 404, resposta.text[:200])
                    corpos.add(re.sub(r'value="[^"]+"', "", resposta.text))
            for rota in ("algo", "contrato", "foto_nova", "nao_aprovar", "nao_fui_eu", "capturar"):
                with self.subTest(usuario=usuario.login, rota=rota):
                    self.assertEqual(self.url_open(AREA + "/pedido/%d/%s" % (outro.id, rota),
                                                   allow_redirects=False).status_code, 404)
        self.assertEqual(len(corpos), 1, "a recusa é a MESMA página")
        outro.invalidate_recordset()
        self.assertEqual(outro.estado, "pendente")
        self.assertFalse(outro.message_ids.filtered(lambda m: "Rosana" in (m.body or "")))

    def test_ato_sem_token_do_formulario_e_recusado(self):
        resposta = self.url_open(self._pagina(self.cad) + "/aprovar",
                                 data=dict(self._checklist_ok(self.cad), ato="A" * 24),
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 400)
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "pendente")

    def test_rpc_nao_chega_aos_atos_nem_aos_campos_novos(self):
        self.authenticate(self.recep1.login, self.recep1.login + "x" * (8 - len(self.recep1.login)))
        for modelo, metodo in (("gz.recepcao.acao", "_gz_aprovar"),
                               ("gz.recepcao.contrato", "_gz_criar"),
                               ("gz.recepcao.relatorio", "_gz_linhas"),
                               ("gz.recepcao.ato", "_gz_marcar")):
            with self.subTest(metodo=metodo), self.assertRaises(JsonRpcException):
                self.make_jsonrpc_request("/web/dataset/call_kw/%s/%s" % (modelo, metodo), {
                    "model": modelo, "method": metodo, "args": [], "kwargs": {}})
        # a equipe interna não grava os campos do servidor
        interno = self.interno
        with self.assertRaises(AccessError):
            self.cad.with_user(interno).write({"gz_rc_versao_aprovada": "forjada"})

    # ── R1-B1: a identidade da recepcionista ───────────────────────────
    def test_r1b1_recepcionista_nao_troca_o_proprio_nome_por_rpc(self):
        self.authenticate(self.recep1.login, self.recep1.login + "x" * (8 - len(self.recep1.login)))
        for campo, valor in (("name", "Gestor Geral"), ("phone", "48999990000"),
                             ("email", "gestor@exemplo.com"), ("signature", "<p>Gestor</p>")):
            with self.subTest(campo=campo), self.assertRaises(JsonRpcException):
                self.make_jsonrpc_request("/web/dataset/call_kw/res.users/write", {
                    "model": "res.users", "method": "write",
                    "args": [[self.recep1.id], {campo: valor}], "kwargs": {}})
        self.recep1.invalidate_recordset()
        self.assertEqual(self.recep1.name, "Rosana Recepção ALF")
        with self.assertRaises(AccessError):
            self.recep1.with_user(self.recep1).write({"name": "Gestor Geral"})
        # o idioma e o fuso continuam dela; o administrador renomeia
        self.recep1.with_user(self.recep1).write({"tz": "America/Sao_Paulo"})
        self.recep1.write({"name": "Rosana Martins"})
        self.assertEqual(self.recep1.name, "Rosana Martins")
        # o portal comum (paciente) continua podendo trocar o próprio nome
        self.portal_sem_grupo.with_user(self.portal_sem_grupo).write({"name": "Paulo P. Comum"})
        self.assertEqual(self.portal_sem_grupo.name, "Paulo P. Comum")

    def test_autoria_e_marca_dagua_com_o_nome_do_banco(self):
        """O nome na marca-d'água e na nota é o do usuário no banco, nunca do contexto."""
        html = self.url_open(self._pagina(self.cad)).text
        self.assertIn("Rosana · Convsul ALF", html)
        self.assertNotIn("Forjado", html)
        with self.assertRaises(UserError):
            self.env["gz.recepcao.acao"]._gz_motivo("M9", "")
